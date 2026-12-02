from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from .models import TaskHistory
from .services import create_board, add_member, create_task, update_task, remove_member


class WorkflowTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user('owner')
        self.member = U.objects.create_user('member')
        self.outsider = U.objects.create_user('outsider')
        self.board = create_board(self.owner, 'Разработка')
        add_member(self.owner, self.board.pk, self.member)
        self.column = self.board.columns.first()

    def test_board_defaults(self):
        self.assertEqual(self.board.columns.count(), 3)
        self.assertEqual(self.board.boardmember_set.count(), 2)

    def test_history_and_move(self):
        t = create_task(self.owner, self.column.pk, 'Задача', assignee_id=self.member.pk)
        update_task(self.member, t.pk, column_id=self.board.columns.last().pk)
        self.assertEqual(TaskHistory.objects.filter(task=t).count(), 2)

    def test_outsider_denied(self):
        with self.assertRaises(PermissionDenied):
            create_task(self.outsider, self.column.pk, 'Нет доступа')

    def test_invalid_assignee(self):
        with self.assertRaises(ValidationError):
            create_task(self.owner, self.column.pk, 'Задача', assignee_id=self.outsider.pk)

    def test_cross_board_move_denied(self):
        other = create_board(self.owner, 'Другая')
        t = create_task(self.owner, self.column.pk, 'Задача')
        with self.assertRaises(ValidationError):
            update_task(self.owner, t.pk, column_id=other.columns.first().pk)
        t.refresh_from_db()
        self.assertEqual(t.column_id, self.column.pk)
        self.assertEqual(t.history.count(), 1)

    def test_assigned_member_cannot_leave(self):
        create_task(self.owner, self.column.pk, 'Задача', assignee_id=self.member.pk)
        with self.assertRaises(ValidationError):
            remove_member(self.owner, self.board.pk, self.member.pk)


class InterfaceTests(WorkflowTests):
    def test_login_required(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_board_page(self):
        self.client.force_login(self.owner)
        response = self.client.get(f'/boards/{self.board.pk}/')
        self.assertContains(response, 'Разработка')
        self.assertContains(response, 'Новая задача')

    def test_board_hidden_from_outsider(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(f'/boards/{self.board.pk}/').status_code, 403)

    def test_task_form(self):
        self.client.force_login(self.owner)
        response = self.client.post(f'/boards/{self.board.pk}/tasks/new/', {
            'title': 'Задача через форму', 'description': '',
            'column': self.column.pk, 'assignee': '', 'priority': 'medium', 'due_at': '',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.column.tasks.filter(title='Задача через форму').exists())


class ManagementTests(WorkflowTests):
    def test_member_cannot_manage(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(f'/boards/{self.board.pk}/settings/').status_code, 403)

    def test_owner_can_add_column(self):
        self.client.force_login(self.owner)
        response = self.client.post(f'/boards/{self.board.pk}/settings/', {'action': 'add_column', 'title': 'Проверка'})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.board.columns.filter(title='Проверка').exists())

    def test_nonempty_column_not_deleted(self):
        from .services import delete_column
        create_task(self.owner, self.column.pk, 'Сохранить')
        with self.assertRaises(ValidationError):
            delete_column(self.owner, self.board.pk, self.column.pk)
        self.assertTrue(self.board.columns.filter(pk=self.column.pk).exists())

    def test_column_shift(self):
        from .services import shift_column
        shift_column(self.owner, self.board.pk, self.column.pk, 'right')
        self.column.refresh_from_db()
        self.assertEqual(self.column.position, 1)

    def test_report_counts_and_zero_columns(self):
        create_task(self.owner, self.column.pk, 'Активная', assignee_id=self.member.pk)
        create_task(self.owner, self.board.columns.last().pk, 'Готовая')
        self.client.force_login(self.owner)
        response = self.client.get(f'/boards/{self.board.pk}/reports/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total'], 2)
        self.assertEqual(response.context['done'], 1)
        self.assertEqual(response.context['percent'], 50)
        self.assertEqual([c.total for c in response.context['columns']], [1, 0, 1])
        workload = {u.pk: u.total for u in response.context['workload']}
        self.assertEqual(workload[self.member.pk], 1)
        self.assertEqual(workload[self.owner.pk], 0)

    def test_report_denied_to_outsider(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(f'/boards/{self.board.pk}/reports/').status_code, 403)

    def test_report_search(self):
        create_task(self.owner, self.column.pk, 'Уникальное название')
        create_task(self.owner, self.column.pk, 'Другая задача')
        self.client.force_login(self.owner)
        response = self.client.get(f'/boards/{self.board.pk}/reports/', {'q': 'Уникальное'})
        self.assertEqual(len(response.context['tasks']), 1)
        self.assertEqual(response.context['total'], 2)
