import csv
import io
from datetime import datetime, timezone as dt_timezone, timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse
from .models import TaskHistory
from .services import create_board, create_task, update_task, set_archived, edit_column
from .csv_export import safe_cell


class ImprovementTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user('owner6')
        self.outsider = get_user_model().objects.create_user('outsider6')
        self.board = create_board(self.owner, 'Обновление')
        self.column = self.board.columns.first()
        self.task = create_task(self.owner, self.column.pk, 'Проверить', assignee_id=self.owner.pk)
        self.client.force_login(self.owner)

    def test_equivalent_timezone_does_not_add_history(self):
        due = datetime(2027, 1, 2, 19, 0, 0, 123456, tzinfo=dt_timezone.utc)
        update_task(self.owner, self.task.pk, due_at=due)
        count = self.task.history.count()
        update_task(self.owner, self.task.pk, due_at=due.astimezone(dt_timezone(timedelta(hours=3))))
        self.assertEqual(self.task.history.count(), count)

    def test_real_date_change_is_logged(self):
        due = datetime(2027, 1, 2, 19, tzinfo=dt_timezone.utc)
        update_task(self.owner, self.task.pk, due_at=due)
        update_task(self.owner, self.task.pk, due_at=due+timedelta(hours=1))
        self.assertIn('due_at', self.task.history.last().changes)

    def test_names_survive_column_rename(self):
        done = self.board.columns.last()
        update_task(self.owner, self.task.pk, column_id=done.pk)
        edit_column(self.owner, self.board.pk, self.column.pk, 'Входящие')
        response = self.client.get(reverse('task_history', args=[self.task.pk]))
        self.assertContains(response, 'Колонка')
        self.assertContains(response, 'Новые')
        self.assertContains(response, 'Готово')
        self.assertNotContains(response, '<td>column_id</td>')

    def test_old_date_only_format_event(self):
        event = TaskHistory.objects.create(task=self.task, actor=self.owner, event_type='updated', changes={
            'due_at': {'old': '2026-11-20T19:00:00Z', 'new': '2026-11-20T22:00:00+03:00'}})
        response = self.client.get(reverse('task_history', args=[self.task.pk]))
        self.assertEqual(response.status_code, 200)
        event.refresh_from_db()
        self.assertEqual(event.changes['due_at']['old'], '2026-11-20T19:00:00Z')
        self.assertContains(response, 'фактические значения совпадают')

    def test_archive_excluded_restore_included(self):
        self.client.post(reverse('task_archive', args=[self.task.pk]), {'action': 'archive'})
        self.task.refresh_from_db()
        self.assertIsNotNone(self.task.archived_at)
        self.assertNotContains(self.client.get(reverse('board', args=[self.board.pk])), 'Проверить')
        self.assertContains(self.client.get(reverse('archive_list', args=[self.board.pk])), 'Проверить')
        response = self.client.get(reverse('reports', args=[self.board.pk]))
        self.assertEqual(response.context['total'], 0)
        self.assertEqual([c.total for c in response.context['columns']], [0, 0, 0])
        self.client.post(reverse('task_archive', args=[self.task.pk]), {'action': 'restore'})
        self.task.refresh_from_db()
        self.assertIsNone(self.task.archived_at)
        self.assertEqual(self.task.column_id, self.column.pk)
        self.assertEqual(self.task.history.count(), 3)
        self.assertContains(self.client.get(reverse('board', args=[self.board.pk])), 'Проверить')

    def test_archive_idempotent(self):
        set_archived(self.owner, self.task.pk, True)
        set_archived(self.owner, self.task.pk, True)
        self.assertEqual(self.task.history.count(), 2)
        set_archived(self.owner, self.task.pk, False)
        set_archived(self.owner, self.task.pk, False)
        self.assertEqual(self.task.history.count(), 3)

    def test_archive_requires_post_and_csrf(self):
        url = reverse('task_archive', args=[self.task.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.owner)
        self.assertEqual(strict.post(url, {'action': 'archive'}).status_code, 403)

    def test_archive_bad_action(self):
        response = self.client.post(reverse('task_archive', args=[self.task.pk]), {'action': 'delete'})
        self.assertEqual(response.status_code, 400)
        self.task.refresh_from_db()
        self.assertIsNone(self.task.archived_at)

    def test_outsider_denied_archive_history_csv(self):
        self.client.force_login(self.outsider)
        for url in [reverse('archive_list', args=[self.board.pk]), reverse('task_history', args=[self.task.pk]), reverse('reports', args=[self.board.pk])+'?download=csv']:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(reverse('task_archive', args=[self.task.pk]), {'action': 'archive'}).status_code, 403)

    def test_csv_encoding_and_filter(self):
        create_task(self.owner, self.column.pk, 'Другая задача')
        response = self.client.get(reverse('reports', args=[self.board.pk]), {'download': 'csv', 'q': 'Проверить'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'\xef\xbb\xbf'))
        self.assertIn('attachment;', response['Content-Disposition'])
        rows = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][1], 'Проверить')
        self.assertEqual(rows[1][4], 'owner6')

    def test_csv_excludes_archived(self):
        set_archived(self.owner, self.task.pk, True)
        response = self.client.get(reverse('reports', args=[self.board.pk]), {'download': 'csv'})
        rows = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual(len(rows), 1)

    def test_csv_formula_protection(self):
        for text in ['=1+1', '  +1', '-1', '@SUM(A1)', '\ttext', '\rtext', '\ntext']:
            self.assertTrue(safe_cell(text).startswith("'"))
        self.assertEqual(safe_cell('Обычный текст'), 'Обычный текст')
        update_task(self.owner, self.task.pk, title='=1+1', description='Текст; с "кавычками"\nи переносом')
        response = self.client.get(reverse('reports', args=[self.board.pk]), {'download': 'csv'})
        rows = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual(rows[1][1], "'=1+1")
        self.assertEqual(rows[1][2], 'Текст; с "кавычками"\nи переносом')

    def test_invalid_assignee_parameter(self):
        self.assertEqual(self.client.get(reverse('reports', args=[self.board.pk]), {'assignee': 'abc'}).status_code, 404)

    def test_board_and_report_show_controls(self):
        self.assertContains(self.client.get(reverse('board', args=[self.board.pk])), 'Архив задач')
        self.assertContains(self.client.get(reverse('reports', args=[self.board.pk])), 'Скачать CSV')
