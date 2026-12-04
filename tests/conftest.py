"""Pytest 共享夹具，统一隔离数据库与本地数据目录。"""

from pathlib import Path

import pytest

from deskmind.core.events import AppEventBus
from deskmind.database.connection import DatabaseManager
from deskmind.repositories.note_repository import NoteRepository
from deskmind.repositories.settings_repository import SettingsRepository
from deskmind.repositories.task_repository import TaskRepository
from deskmind.services.note_service import NoteService
from deskmind.services.settings_service import SettingsService
from deskmind.services.task_service import TaskService


@pytest.fixture
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """为每个测试提供独立的 DESKMIND_DATA_DIR，避免污染用户本地数据。"""
    data_dir = tmp_path / "deskmind_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DESKMIND_DATA_DIR", str(data_dir))
    return data_dir


@pytest.fixture
def db_path(isolated_data_dir: Path) -> Path:
    """返回隔离测试数据库路径。"""
    return isolated_data_dir / "data" / "deskmind.db"


@pytest.fixture
def db_manager(db_path: Path) -> DatabaseManager:
    """初始化并返回 DatabaseManager 实例。"""
    manager = DatabaseManager(db_path)
    manager.initialize()
    return manager


@pytest.fixture
def event_bus() -> AppEventBus:
    """返回测试用 Qt 事件总线（无需显示界面即可发射/连接信号）。"""
    return AppEventBus()


@pytest.fixture
def task_repo(db_manager: DatabaseManager) -> TaskRepository:
    return TaskRepository(db_manager)


@pytest.fixture
def note_repo(db_manager: DatabaseManager) -> NoteRepository:
    return NoteRepository(db_manager)


@pytest.fixture
def settings_repo(db_manager: DatabaseManager) -> SettingsRepository:
    return SettingsRepository(db_manager)


@pytest.fixture
def task_service(task_repo: TaskRepository, event_bus: AppEventBus) -> TaskService:
    return TaskService(task_repo, event_bus)


@pytest.fixture
def note_service(
    note_repo: NoteRepository,
    task_repo: TaskRepository,
    settings_repo: SettingsRepository,
    event_bus: AppEventBus,
) -> NoteService:
    return NoteService(note_repo, task_repo, settings_repo, event_bus)


@pytest.fixture
def settings_service(
    settings_repo: SettingsRepository, event_bus: AppEventBus
) -> SettingsService:
    return SettingsService(settings_repo, event_bus)
