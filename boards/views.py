from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .forms import BoardForm, TaskForm
from .models import Board, BoardColumn, Task
from .services import access, create_board, create_task, update_task


def checked_board(user, pk):
    board = get_object_or_404(Board, pk=pk)
    access(board, user)
    return board


@login_required
def home(request):
    boards = Board.objects.filter(boardmember__user=request.user).order_by('-created_at')
    return render(request, 'boards/home.html', {'boards': boards})


@login_required
def board_create(request):
    form = BoardForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        board = create_board(request.user, **form.cleaned_data)
        return redirect('board', pk=board.pk)
    return render(request, 'boards/form.html', {'form': form, 'heading': 'Новая доска'})


@login_required
def board_detail(request, pk):
    board = checked_board(request.user, pk)
    tasks = Task.objects.filter(archived_at__isnull=True).select_related('assignee').order_by('-created_at')
    columns = board.columns.prefetch_related(Prefetch('tasks', queryset=tasks, to_attr='cards'))
    return render(request, 'boards/board.html', {'board': board, 'columns': columns, 'now': timezone.now()})


@login_required
def task_edit(request, board_id, pk=None):
    board = checked_board(request.user, board_id)
    task = get_object_or_404(Task, pk=pk, column__board=board) if pk else None
    form = TaskForm(request.POST if request.method == 'POST' else None, instance=task, board=board)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        fields = {k: data[k] for k in ['title', 'description', 'priority', 'due_at']}
        fields['assignee_id'] = data['assignee'].pk if data['assignee'] else None
        try:
            if task:
                update_task(request.user, task.pk, column_id=data['column'].pk, **fields)
            else:
                create_task(request.user, data['column'].pk, **fields)
            messages.success(request, 'Задача сохранена')
            return redirect('board', pk=board.pk)
        except ValidationError as error:
            form.add_error(None, error)
    return render(request, 'boards/form.html', {'form': form, 'heading': 'Изменить задачу' if task else 'Новая задача', 'board': board})


@login_required
@require_POST
def task_move(request, pk):
    task = get_object_or_404(Task.objects.select_related('column'), pk=pk)
    board = checked_board(request.user, task.column.board_id)
    column = get_object_or_404(BoardColumn, pk=request.POST.get('column', ''), board=board)
    update_task(request.user, task.pk, column_id=column.pk)
    return redirect('board', pk=board.pk)


@login_required
def task_history(request, pk):
    task = get_object_or_404(Task.objects.select_related('column__board'), pk=pk)
    access(task.column.board, request.user)
    from .history_display import present_events
    events = present_events(list(task.history.select_related('actor')), task.column.board_id)
    return render(request, 'boards/history.html', {'task': task, 'board': task.column.board, 'events': events})


@login_required
def board_settings(request, pk):
    from .forms import ColumnForm, MemberForm
    from .services import add_member, remove_member, add_column, edit_column, delete_column, shift_column
    board = checked_board(request.user, pk)
    access(board, request.user, owner=True)
    member_form = MemberForm(board=board)
    column_form = ColumnForm()
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'add_member':
                member_form = MemberForm(request.POST, board=board)
                if member_form.is_valid():
                    add_member(request.user, board.pk, member_form.cleaned_data['user'])
                else:
                    return render(request, 'boards/settings.html', {'board': board, 'member_form': member_form, 'column_form': column_form, 'members': board.boardmember_set.select_related('user'), 'columns': board.columns.all()})
            elif action == 'remove_member':
                from .models import BoardMember
                member = get_object_or_404(BoardMember, pk=request.POST.get('member_id'), board=board)
                remove_member(request.user, board.pk, member.user_id)
            elif action in ['add_column', 'edit_column']:
                column_form = ColumnForm(request.POST)
                if not column_form.is_valid():
                    raise ValidationError('Проверьте название колонки (не более 100 символов)')
                if action == 'add_column':
                    add_column(request.user, board.pk, **column_form.cleaned_data)
                else:
                    column = get_object_or_404(BoardColumn, pk=request.POST.get('column_id'), board=board)
                    edit_column(request.user, board.pk, column.pk, **column_form.cleaned_data)
            elif action in ['delete_column', 'left', 'right']:
                column = get_object_or_404(BoardColumn, pk=request.POST.get('column_id'), board=board)
                if action == 'delete_column':
                    delete_column(request.user, board.pk, column.pk)
                else:
                    shift_column(request.user, board.pk, column.pk, action)
            else:
                raise ValidationError('Неизвестное действие')
        except ValidationError as error:
            messages.error(request, '; '.join(error.messages))
        else:
            messages.success(request, 'Изменения сохранены')
        return redirect('board_settings', pk=board.pk)
    return render(request, 'boards/settings.html', {'board': board, 'member_form': member_form, 'column_form': column_form, 'members': board.boardmember_set.select_related('user'), 'columns': board.columns.all()})


@login_required
def reports(request, pk):
    from django.db.models import Count, Q
    from django.contrib.auth import get_user_model
    board = checked_board(request.user, pk)
    tasks = Task.objects.filter(column__board=board, archived_at__isnull=True).select_related('column', 'assignee')
    query = request.GET.get('q', '').strip()
    selected = request.GET.get('assignee', '')
    members = get_user_model().objects.filter(boardmember__board=board).order_by('username')
    filtered = tasks
    if query:
        filtered = filtered.filter(Q(title__icontains=query) | Q(description__icontains=query))
    if selected:
        if not selected.isdecimal():
            from django.http import Http404
            raise Http404('Неверный исполнитель')
        member = get_object_or_404(members, pk=selected)
        filtered = filtered.filter(assignee=member)
    if request.GET.get('download') == 'csv':
        from .csv_export import tasks_response
        return tasks_response(filtered.order_by('due_at', 'id'), board.pk)
    now = timezone.now()
    overdue = tasks.filter(column__is_done=False, due_at__lt=now).order_by('due_at', 'id')
    columns = list(board.columns.annotate(total=Count('tasks', filter=Q(tasks__archived_at__isnull=True))).order_by('position'))
    maximum = max([c.total for c in columns] + [1])
    for column in columns:
        column.bar_width = round(column.total / maximum * 100)
    workload = list(members.annotate(total=Count('assigned_tasks', filter=Q(assigned_tasks__column__board=board, assigned_tasks__column__is_done=False, assigned_tasks__archived_at__isnull=True))).order_by('-total', 'username'))
    priorities = tasks.values('priority').annotate(total=Count('id')).order_by('-total', 'priority')
    labels = dict(Task.Priority.choices)
    priority_rows = [{'label': labels.get(row['priority'], row['priority']), 'total': row['total']} for row in priorities]
    total = tasks.count()
    done = tasks.filter(column__is_done=True).count()
    return render(request, 'boards/reports.html', {
        'board': board, 'members': members, 'query': query, 'selected': selected,
        'tasks': filtered.order_by('due_at', 'id'), 'overdue': overdue,
        'columns': columns, 'workload': workload, 'priorities': priority_rows,
        'total': total, 'done': done, 'percent': round(done / total * 100) if total else 0,
        'now': now,
    })


@login_required
def archive_list(request, pk):
    board = checked_board(request.user, pk)
    tasks = Task.objects.filter(column__board=board, archived_at__isnull=False).select_related('column', 'assignee').order_by('-archived_at', '-id')
    return render(request, 'boards/archive.html', {'board': board, 'tasks': tasks})


@login_required
@require_POST
def task_archive(request, pk):
    from .services import set_archived
    task = get_object_or_404(Task.objects.select_related('column'), pk=pk)
    board = checked_board(request.user, task.column.board_id)
    action = request.POST.get('action')
    if action not in ['archive', 'restore']:
        from django.http import HttpResponseBadRequest
        return HttpResponseBadRequest('Неизвестное действие')
    set_archived(request.user, task.pk, action == 'archive')
    messages.success(request, 'Задача перенесена в архив' if action == 'archive' else 'Задача восстановлена')
    return redirect('board' if action == 'archive' else 'archive_list', pk=board.pk)
