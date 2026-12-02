from django.db import migrations


FORWARD = r"""
-- Не исправляем существующие данные автоматически.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM boards_board b WHERE NOT EXISTS (
            SELECT 1 FROM boards_boardmember m
            WHERE m.board_id=b.id AND m.user_id=b.owner_id
        )
    ) THEN
        RAISE EXCEPTION 'Migration stopped: a board owner is not a member of their board';
    END IF;
    IF EXISTS (
        SELECT 1 FROM boards_task t JOIN boards_boardcolumn c ON c.id=t.column_id
        WHERE t.assignee_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM boards_boardmember m
            WHERE m.board_id=c.board_id AND m.user_id=t.assignee_id
        )
    ) THEN
        RAISE EXCEPTION 'Migration stopped: a task assignee is not a board member';
    END IF;
END $$;

-- Запись в одну строку доски сериализует конфликтующие операции.
-- Это также вызывает serialization failure для устаревшего снимка
-- при REPEATABLE READ вместо молчаливого пропуска конфликта.
CREATE FUNCTION tb_guard_task() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target_board bigint;
    previous_board bigint;
BEGIN
    SELECT board_id INTO target_board FROM boards_boardcolumn WHERE id=NEW.column_id;
    IF target_board IS NULL THEN
        RAISE EXCEPTION 'Task column does not exist' USING ERRCODE='23503';
    END IF;
    UPDATE boards_board SET title=title WHERE id=target_board;
    IF TG_OP='UPDATE' THEN
        SELECT board_id INTO previous_board FROM boards_boardcolumn WHERE id=OLD.column_id;
        IF previous_board IS DISTINCT FROM target_board THEN
            RAISE EXCEPTION 'Moving tasks between boards is forbidden' USING ERRCODE='23514';
        END IF;
    END IF;
    IF NEW.assignee_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM boards_boardmember WHERE board_id=target_board AND user_id=NEW.assignee_id
    ) THEN
        RAISE EXCEPTION 'Assignee must be a board member' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER tb_task_guard BEFORE INSERT OR UPDATE ON boards_task
FOR EACH ROW EXECUTE FUNCTION tb_guard_task();

CREATE FUNCTION tb_guard_member() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target_board bigint;
BEGIN
    IF TG_OP='UPDATE' THEN
        IF NEW.board_id IS DISTINCT FROM OLD.board_id OR NEW.user_id IS DISTINCT FROM OLD.user_id THEN
            RAISE EXCEPTION 'Membership identity cannot be changed; delete and insert instead' USING ERRCODE='23514';
        END IF;
    END IF;
    IF TG_OP='DELETE' THEN target_board := OLD.board_id;
    ELSE target_board := NEW.board_id;
    END IF;
    UPDATE boards_board SET title=title WHERE id=target_board;
    IF TG_OP='DELETE' AND EXISTS (
        SELECT 1 FROM boards_task t JOIN boards_boardcolumn c ON c.id=t.column_id
        WHERE c.board_id=target_board AND t.assignee_id=OLD.user_id
    ) THEN
        RAISE EXCEPTION 'Unassign tasks before removing this member' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER tb_member_guard BEFORE INSERT OR UPDATE OR DELETE ON boards_boardmember
FOR EACH ROW EXECUTE FUNCTION tb_guard_member();

CREATE FUNCTION tb_guard_column() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.board_id IS DISTINCT FROM OLD.board_id THEN
        RAISE EXCEPTION 'A column cannot change its board' USING ERRCODE='23514';
    END IF;
    UPDATE boards_board SET title=title WHERE id=NEW.board_id;
    IF NEW.is_done IS DISTINCT FROM OLD.is_done AND EXISTS (
        SELECT 1 FROM boards_task WHERE column_id=OLD.id
    ) THEN
        RAISE EXCEPTION 'Only empty columns can change completion flag' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER tb_column_guard BEFORE UPDATE ON boards_boardcolumn
FOR EACH ROW EXECUTE FUNCTION tb_guard_column();

-- Отложенная проверка: create_board сначала создает доску, затем участие,
-- и только в конце транзакции проверяется итоговое состояние.
CREATE FUNCTION tb_check_owner() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target_board bigint;
BEGIN
    IF TG_TABLE_NAME='boards_board' THEN target_board := NEW.id;
    ELSE target_board := OLD.board_id;
    END IF;
    IF EXISTS (
        SELECT 1 FROM boards_board b WHERE b.id=target_board AND NOT EXISTS (
            SELECT 1 FROM boards_boardmember m WHERE m.board_id=b.id AND m.user_id=b.owner_id
        )
    ) THEN
        RAISE EXCEPTION 'Board owner must remain a board member' USING ERRCODE='23514';
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER tb_owner_after_board
AFTER INSERT OR UPDATE OF owner_id ON boards_board
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION tb_check_owner();
CREATE CONSTRAINT TRIGGER tb_owner_after_member
AFTER DELETE ON boards_boardmember
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION tb_check_owner();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS tb_owner_after_member ON boards_boardmember;
DROP TRIGGER IF EXISTS tb_owner_after_board ON boards_board;
DROP TRIGGER IF EXISTS tb_column_guard ON boards_boardcolumn;
DROP TRIGGER IF EXISTS tb_member_guard ON boards_boardmember;
DROP TRIGGER IF EXISTS tb_task_guard ON boards_task;
DROP FUNCTION IF EXISTS tb_check_owner();
DROP FUNCTION IF EXISTS tb_guard_column();
DROP FUNCTION IF EXISTS tb_guard_member();
DROP FUNCTION IF EXISTS tb_guard_task();
"""


def require_postgresql(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        raise RuntimeError('TaskBoard database guards require PostgreSQL, not SQLite')


class Migration(migrations.Migration):
    atomic = True
    dependencies = [('boards', '0001_initial')]
    operations = [
        migrations.RunPython(require_postgresql, migrations.RunPython.noop),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
