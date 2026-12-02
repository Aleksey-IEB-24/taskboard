"""Все пользовательские операции записи проходят через этот модуль."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from .models import Board, BoardMember, BoardColumn, Task, TaskHistory
from .history_display import canonical_value, make_changes


def access(board, actor, owner=False):
    if not actor.is_active or not BoardMember.objects.filter(board=board, user=actor).exists():
        raise PermissionDenied('Нет доступа к доске')
    if owner and board.owner_id != actor.pk:
        raise PermissionDenied('Действие доступно только владельцу')


def snapshot(task):
    fields = ['title', 'description', 'column_id', 'assignee_id', 'priority', 'due_at', 'archived_at']
    return {f: canonical_value(getattr(task, f)) for f in fields}


@transaction.atomic
def create_board(actor, title, description=''):
    if not actor.is_active:
        raise PermissionDenied
    if not title.strip():
        raise ValidationError('Название обязательно')
    board = Board.objects.create(owner=actor, title=title.strip(), description=description)
    BoardMember.objects.create(board=board, user=actor)
    for position, title in enumerate(['Новые', 'В работе', 'Готово']):
        BoardColumn.objects.create(board=board, title=title, position=position, is_done=position == 2)
    return board


@transaction.atomic
def add_member(actor, board_id, user):
    board = Board.objects.select_for_update().get(pk=board_id)
    access(board, actor, owner=True)
    if not user.is_active:
        raise ValidationError('Пользователь неактивен')
    return BoardMember.objects.get_or_create(board=board, user=user)[0]


@transaction.atomic
def remove_member(actor, board_id, user_id):
    board = Board.objects.select_for_update().get(pk=board_id)
    access(board, actor, owner=True)
    if board.owner_id == user_id:
        raise ValidationError('Нельзя исключить владельца')
    if Task.objects.filter(column__board=board, assignee_id=user_id).exists():
        raise ValidationError('Сначала снимите назначения задач')
    BoardMember.objects.filter(board=board, user_id=user_id).delete()


def validate_task(task, board):
    if task.column.board_id != board.pk:
        raise ValidationError('Перенос между досками запрещен')
    if task.assignee_id and not BoardMember.objects.filter(board=board, user_id=task.assignee_id).exists():
        raise ValidationError('Исполнитель не участвует в доске')
    if not task.title.strip():
        raise ValidationError('Название обязательно')
    task.full_clean()


@transaction.atomic
def create_task(actor, column_id, title, **fields):
    column = BoardColumn.objects.get(pk=column_id)
    board = Board.objects.select_for_update().get(pk=column.board_id)
    access(board, actor)
    allowed = {'description', 'assignee_id', 'priority', 'due_at'}
    if set(fields) - allowed:
        raise ValidationError('Недопустимые поля')
    task = Task(column=column, author=actor, title=title, **fields)
    validate_task(task, board)
    task.save()
    TaskHistory.objects.create(task=task, actor=actor, event_type='created', changes=make_changes({}, snapshot(task), board.pk))
    return task


@transaction.atomic
def update_task(actor, task_id, **fields):
    board_id = Task.objects.values_list('column__board_id', flat=True).get(pk=task_id)
    board = Board.objects.select_for_update().get(pk=board_id)
    access(board, actor)
    task = Task.objects.select_for_update().get(pk=task_id)
    allowed = {'title', 'description', 'column_id', 'assignee_id', 'priority', 'due_at', 'archived_at'}
    if set(fields) - allowed:
        raise ValidationError('Недопустимые поля')
    before = snapshot(task)
    for name, value in fields.items():
        setattr(task, name, value)
    validate_task(task, board)
    after = snapshot(task)
    changes = make_changes(before, after, board.pk)
    if changes:
        task.save()
        TaskHistory.objects.create(task=task, actor=actor, event_type='updated', changes=changes)
    return task


@transaction.atomic
def add_column(actor, board_id, title, is_done=False):
    from django.db.models import Max
    board = Board.objects.select_for_update().get(pk=board_id)
    access(board, actor, owner=True)
    if not title.strip() or len(title.strip()) > 100:
        raise ValidationError('Название колонки: от 1 до 100 символов')
    maximum = board.columns.aggregate(value=Max('position'))['value']
    return BoardColumn.objects.create(board=board, title=title.strip(), is_done=is_done,
                                      position=0 if maximum is None else maximum + 1)


@transaction.atomic
def edit_column(actor, board_id, column_id, title, is_done=False):
    board = Board.objects.select_for_update().get(pk=board_id)
    access(board, actor, owner=True)
    column = BoardColumn.objects.get(pk=column_id, board=board)
    if not title.strip() or len(title.strip()) > 100:
        raise ValidationError('Название колонки: от 1 до 100 символов')
    if column.is_done != is_done and column.tasks.exists():
        raise ValidationError('Признак завершения можно менять только у пустой колонки. Создайте новую и переместите задачи.')
    column.title, column.is_done = title.strip(), is_done
    column.save(update_fields=['title', 'is_done'])


@transaction.atomic
def delete_column(actor, board_id, column_id):
    board = Board.objects.select_for_update().get(pk=board_id)
    access(board, actor, owner=True)
    column = BoardColumn.objects.get(pk=column_id, board=board)
    if column.tasks.exists():
        raise ValidationError('Сначала переместите все задачи из колонки')
    if board.columns.count() <= 1:
        raise ValidationError('На доске должна остаться хотя бы одна колонка')
    column.delete()


@transaction.atomic
def shift_column(actor, board_id, column_id, direction):
    board = Board.objects.select_for_update().get(pk=board_id)
    access(board, actor, owner=True)
    if direction not in ['left', 'right']:
        raise ValidationError('Неизвестное направление')
    columns = list(board.columns.order_by('position'))
    index = next((i for i, c in enumerate(columns) if c.pk == column_id), None)
    if index is None:
        raise ValidationError('Колонка не найдена')
    target = index + (-1 if direction == 'left' else 1)
    if 0 <= target < len(columns):
        first, second = columns[index], columns[target]
        first.position, second.position = second.position, first.position
        first.save(update_fields=['position'])
        second.save(update_fields=['position'])


@transaction.atomic
def set_archived(actor, task_id, archived):
    from django.utils import timezone
    board_id = Task.objects.values_list('column__board_id', flat=True).get(pk=task_id)
    board = Board.objects.select_for_update().get(pk=board_id)
    access(board, actor)
    task = Task.objects.select_for_update().get(pk=task_id)
    if bool(task.archived_at) == archived:
        return task
    return update_task(actor, task.pk, archived_at=timezone.now() if archived else None)
