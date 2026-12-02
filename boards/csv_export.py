import csv
from django.http import HttpResponse
from django.utils import timezone


def safe_cell(value):
    text = '' if value is None else str(value)
    # Защита от формул при открытии пользовательских строк в Excel/LibreOffice.
    if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')):
        return "'" + text
    return text


def tasks_response(tasks, board_id):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="taskboard_{board_id}_tasks.csv"'
    response.write('\ufeff')  # UTF-8 BOM для Excel.
    writer = csv.writer(response, delimiter=';')
    writer.writerow(['ID', 'Название', 'Описание', 'Колонка', 'Исполнитель', 'Приоритет', 'Срок'])
    for task in tasks.iterator():
        due = timezone.localtime(task.due_at).strftime('%d.%m.%Y %H:%M:%S %z') if task.due_at else ''
        writer.writerow([safe_cell(v) for v in [task.pk, task.title, task.description,
            task.column.title, task.assignee.username if task.assignee else '', task.get_priority_display(), due]])
    return response
