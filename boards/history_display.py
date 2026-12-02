"""Представление истории без изменения исходных записей журнала."""
from datetime import datetime, timezone as dt_timezone
from django.contrib.auth import get_user_model
from django.utils import timezone
from .models import BoardColumn, Task

LABELS = {
    'title': 'Название', 'description': 'Описание', 'column_id': 'Колонка',
    'assignee_id': 'Исполнитель', 'priority': 'Приоритет', 'due_at': 'Срок',
    'archived_at': 'Архивирование',
}


def parsed_date(value):
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return dt if timezone.is_aware(dt) else None
    except ValueError:
        return None


def canonical_value(value):
    if isinstance(value, datetime):
        if timezone.is_naive(value):
            value = timezone.make_aware(value)
        return value.astimezone(dt_timezone.utc).isoformat(timespec='microseconds')
    return value


def relation_names(changes, board_id):
    # Не подставляем названия объектов чужих досок в старые записи.
    columns = {str(c.pk): c.title for c in BoardColumn.objects.filter(board_id=board_id)}
    users = {str(u.pk): u.username for u in get_user_model().objects.filter(boardmember__board_id=board_id)}
    return columns, users


def display_value(field, value, columns, users):
    if value is None:
        return 'Не назначен' if field == 'assignee_id' else '—'
    if field == 'column_id':
        return columns.get(str(value), f'Колонка #{value} (нет в текущем списке)')
    if field == 'assignee_id':
        return users.get(str(value), f'Пользователь #{value} (нет в текущем составе)')
    if field == 'priority':
        return dict(Task.Priority.choices).get(value, value)
    if field in ['due_at', 'archived_at']:
        dt = parsed_date(value)
        if dt:
            return timezone.localtime(dt).strftime('%d.%m.%Y %H:%M:%S %z')
    return str(value) if value != '' else '(пусто)'


def make_changes(before, after, board_id):
    raw = {k: {'old': before.get(k), 'new': v} for k, v in after.items() if before.get(k) != v}
    columns, users = relation_names(raw, board_id)
    for field, change in raw.items():
        if field in ['column_id', 'assignee_id']:
            # Снимки имен: новые события останутся понятными после переименования.
            change['old_display'] = display_value(field, change['old'], columns, users)
            change['new_display'] = display_value(field, change['new'], columns, users)
    return raw


def present_events(events, board_id):
    columns, users = relation_names({}, board_id)
    for event in events:
        event.rows = []
        for field, change in event.changes.items():
            old, new = change.get('old'), change.get('new')
            if field in ['due_at', 'archived_at']:
                old_date, new_date = parsed_date(old), parsed_date(new)
                if old_date is not None and new_date is not None and old_date == new_date:
                    continue  # В старом журнале могло измениться лишь представление часового пояса.
            if old == new:
                continue
            event.rows.append({
                'label': LABELS.get(field, field),
                'old': change.get('old_display', display_value(field, old, columns, users)),
                'new': change.get('new_display', display_value(field, new, columns, users)),
            })
    return events
