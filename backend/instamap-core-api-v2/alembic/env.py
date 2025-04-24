import os
import sys
from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

sys.path.append(os.path.dirname(os.path.dirname(__file__)))
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(__file__)),"app"))
from app.config import settings
from app.models.base import Base
import app.models.category
import app.models.follow
import app.models.post
import app.models.user
import app.models.usersettings
import app.models.message
import app.models.report
import app.models.image
import app.models.notification

config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
target_metadata =  Base.metadata
print(target_metadata)


def get_url():
    return settings.SQLALCHEMY_DATABASE_URI_ALEMBIC


# Список схем, которые нужно игнорировать
EXCLUDE_SCHEMAS = {'tiger', 'tiger_data', 'topology', 'pg_catalog', 'information_schema'}

# Список таблиц, которые нужно игнорировать (включая системные таблицы PostGIS и TIGER)
EXCLUDE_TABLES = {
    'addr', 'county', 'county_lookup', 'zip_state', 'bg', 'spatial_ref_sys', 'zip_lookup',
    'loader_platform', 'tabblock', 'pagc_gaz', 'state', 'direction_lookup', 'tract',
    'cousub', 'zcta5', 'geocode_settings', 'zip_lookup_base', 'faces', 'edges',
    'secondary_unit_lookup', 'state_lookup', 'addrfeat', 'featnames', 'countysub_lookup',
    'tabblock20', 'pagc_rules', 'place', 'zip_state_loc', 'street_type_lookup',
    'geocode_settings_default', 'loader_lookuptables', 'place_lookup', 'zip_lookup_all',
    'pagc_lex', 'layer', 'topology', 'loader_variables'
}

def include_object(object, name, type_, reflected, compare_to):
    """
    Функция фильтрации объектов для автогенерации миграций.
    Игнорирует указанные схемы и таблицы, включая объекты PostGIS/TIGER.
    """
    # Игнорировать таблицы
    if type_ == 'table' and name in EXCLUDE_TABLES:
        return False
    # Игнорировать индексы, связанные с игнорируемыми таблицами
    if type_ == 'index' and object.table.name in EXCLUDE_TABLES:
        return False
    return True

def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """

    configuration = config.get_section(config.config_ini_section)
    configuration["sqlalchemy.url"] = get_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # Сравнивать типы колонок при миграции
            compare_type=True,
            # Сравнивать значения server_default
            compare_server_default=True,
            include_object=include_object
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
