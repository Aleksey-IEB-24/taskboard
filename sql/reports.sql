-- PostgreSQL. Параметры %(...)s передаются отдельным словарем psycopg,
-- НЕ заменяются конкатенацией. Перед выполнением требуется проверка доступа.

-- 1. Доступные доски пользователя
SELECT b.id, b.title FROM boards_board b
JOIN boards_boardmember m ON m.board_id=b.id
WHERE m.user_id=%(user_id)s ORDER BY b.title, b.id;

-- 2. Поиск задач доски
SELECT t.id, t.title, t.priority, c.title AS column_title
FROM boards_task t JOIN boards_boardcolumn c ON c.id=t.column_id
WHERE c.board_id=%(board_id)s AND t.archived_at IS NULL
AND t.title ILIKE '%%' || %(query)s || '%%' ORDER BY t.created_at DESC, t.id;

-- 3. Задачи исполнителя
SELECT t.id, t.title, t.due_at FROM boards_task t
JOIN boards_boardcolumn c ON c.id=t.column_id
WHERE c.board_id=%(board_id)s AND t.assignee_id=%(user_id)s
AND t.archived_at IS NULL ORDER BY t.due_at NULLS LAST, t.id;

-- 4. Просрочка на контрольный момент
SELECT t.id, t.title, %(as_of)s::timestamptz-t.due_at AS overdue
FROM boards_task t JOIN boards_boardcolumn c ON c.id=t.column_id
WHERE c.board_id=%(board_id)s AND NOT c.is_done
AND t.archived_at IS NULL AND t.due_at < %(as_of)s::timestamptz
ORDER BY t.due_at, t.id;

-- 5. Данные диаграммы, включая пустые колонки
SELECT c.id, c.title, COUNT(t.id) AS task_count
FROM boards_boardcolumn c LEFT JOIN boards_task t
ON t.column_id=c.id AND t.archived_at IS NULL
WHERE c.board_id=%(board_id)s
GROUP BY c.id, c.title, c.position ORDER BY c.position;

-- 6. Нагрузка участников: только незавершенные неархивные задачи
SELECT u.id, u.username, COUNT(t.id) AS task_count
FROM boards_boardmember m JOIN auth_user u ON u.id=m.user_id
LEFT JOIN boards_boardcolumn c ON c.board_id=m.board_id AND NOT c.is_done
LEFT JOIN boards_task t ON t.column_id=c.id AND t.assignee_id=u.id AND t.archived_at IS NULL
WHERE m.board_id=%(board_id)s GROUP BY u.id, u.username
ORDER BY task_count DESC, u.username;

-- 7. История задачи
SELECT h.created_at, u.username, h.event_type, h.changes
FROM boards_taskhistory h JOIN auth_user u ON u.id=h.actor_id
WHERE h.task_id=%(task_id)s ORDER BY h.created_at, h.id;

-- 8. Приоритеты
SELECT t.priority, COUNT(*) AS task_count
FROM boards_task t JOIN boards_boardcolumn c ON c.id=t.column_id
WHERE c.board_id=%(board_id)s AND t.archived_at IS NULL
GROUP BY t.priority ORDER BY task_count DESC, t.priority;

-- Статический запрос: общая статистика для администратора
SELECT priority, COUNT(*) FROM boards_task
WHERE archived_at IS NULL GROUP BY priority ORDER BY priority;
