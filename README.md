## Что открыть

- [`prototype-blue/index.html`](prototype-blue/index.html) — автономный кликабельный макет. Открывается прямо в браузере; его данные хранятся только в этом браузере.
- [`chatbot-mockups/preview.html`](chatbot-mockups/preview.html) — статичные экраны помощника. Рядом лежат изображения мобильного сценария и вида в кабинете. Работающий чат-бот пока не добавлен.
- [`docs/BLUE_DASHBOARD.md`](docs/BLUE_DASHBOARD.md) — описание рабочей серверной версии и её ограничений.
- [`CHANGES.md`](CHANGES.md) — перечень добавленных и изменённых файлов по сравнению с MVP 1.0.

## Как запустить рабочую версию

Понадобится Python 3.12. Из корня репозитория:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -e .
mkdir -p private
SAVINGS_SQLITE=1 .venv/bin/python manage.py migrate
SAVINGS_SQLITE=1 .venv/bin/python manage.py blue_demo
SAVINGS_SQLITE=1 DJANGO_DEBUG=1 MONITOR_INTERVAL_SECONDS=60 .venv/bin/python manage.py runserver 127.0.0.1:8000
```

Откройте <http://127.0.0.1:8000/app/>. Логин — `blue_demo`; пароль выводит команда `blue_demo`. В другом терминале из того же каталога запустите периодическую проверку:

```sh
SAVINGS_SQLITE=1 .venv/bin/python manage.py monitor --interval 60
```

При следующем запуске команду `blue_demo` повторять не нужно: она меняет пароль демо-пользователя. База SQLite создаётся локально в `private/blue.sqlite3` и не входит в репозиторий. Для постоянной работы в интернете необходимы отдельный сервер, база данных и настройка развёртывания.

Банковские данные и тарифы демонстрационные. Нет подключения к банкам, перевода средств и внешней рассылки уведомлений. Макеты помощника показывают только предлагаемое оформление и сценарий.
