"""数据仓储层：集中封装所有 SQLite CRUD 操作，禁止 UI 层直接操作 SQL。"""

from deskmind.repositories.note_repository import NoteRepository
from deskmind.repositories.settings_repository import SettingsRepository
from deskmind.repositories.task_repository import TaskRepository

__all__ = ["NoteRepository", "SettingsRepository", "TaskRepository"]
