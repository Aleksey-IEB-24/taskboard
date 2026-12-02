"""Нарушения через ORM без сервисов. Требуется настоящий PostgreSQL."""
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from .models import Board, BoardColumn, BoardMember, Task
from .services import create_board, create_task, add_member


class DatabaseGuardTests(TransactionTestCase):
    def setUp(self):
        users = get_user_model()
        self.owner = users.objects.create_user('guard_owner')
        self.other = users.objects.create_user('guard_outsider')
        self.board = create_board(self.owner, 'Защищенная доска')
        self.column = self.board.columns.first()

    def test_assignment_bypassing_service(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Task.objects.create(column=self.column, author=self.owner, title='Нельзя', assignee=self.other)
        self.assertEqual(Task.objects.count(), 0)

    def test_assignment_update_bypassing_service(self):
        task = create_task(self.owner, self.column.pk, 'Проверка')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Task.objects.filter(pk=task.pk).update(assignee=self.other)
        task.refresh_from_db()
        self.assertIsNone(task.assignee_id)

    def test_cross_board_move_bypassing_service(self):
        second = create_board(self.owner, 'Другая доска')
        task = create_task(self.owner, self.column.pk, 'Задача')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Task.objects.filter(pk=task.pk).update(column=second.columns.first())
        task.refresh_from_db()
        self.assertEqual(task.column_id, self.column.pk)

    def test_assigned_member_deletion(self):
        add_member(self.owner, self.board.pk, self.other)
        create_task(self.owner, self.column.pk, 'Назначено', assignee_id=self.other.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            BoardMember.objects.filter(board=self.board, user=self.other).delete()
        self.assertTrue(BoardMember.objects.filter(board=self.board, user=self.other).exists())

    def test_owner_deletion_at_commit(self):
        # Нет назначений: отказ должен дать именно отложенный триггер владельца.
        with self.assertRaises(IntegrityError), transaction.atomic():
            BoardMember.objects.filter(board=self.board, user=self.owner).delete()
        self.assertTrue(BoardMember.objects.filter(board=self.board, user=self.owner).exists())

    def test_board_without_owner_membership_at_commit(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Board.objects.create(title='Без участия', owner=self.owner)
        self.assertFalse(Board.objects.filter(title='Без участия').exists())

    def test_column_board_immutable(self):
        second = create_board(self.owner, 'Другая')
        with self.assertRaises(IntegrityError), transaction.atomic():
            BoardColumn.objects.filter(pk=self.column.pk).update(board=second)

    def test_membership_identity_immutable(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            BoardMember.objects.filter(board=self.board, user=self.owner).update(user=self.other)

    def test_done_flag_nonempty_column(self):
        create_task(self.owner, self.column.pk, 'Задача')
        with self.assertRaises(IntegrityError), transaction.atomic():
            BoardColumn.objects.filter(pk=self.column.pk).update(is_done=True)

    def test_valid_create_and_triggers_present(self):
        add_member(self.owner, self.board.pk, self.other)
        task = create_task(self.owner, self.column.pk, 'Разрешено', assignee_id=self.other.pk)
        self.assertEqual(task.history.count(), 1)
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM pg_trigger WHERE NOT tgisinternal AND tgname LIKE 'tb_%%'")
            self.assertEqual(cursor.fetchone()[0], 5)
