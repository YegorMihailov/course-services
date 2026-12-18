# Course Services

## О проекте
Микросервисная платформа для автоматизации проверки лабораторных работ.

### Сервисы системы
* **bff** — Backend For Frontend, точка входа для клиентских интерфейсов.
* **code-coordinator** — сервис оркестрации и выполнения студенческого кода.
* **course-service** — сервис управления данными курсов, модулями и задачами.
* **plagiarism-service** — сервис анализа решений на заимствования.

---

## Локальный запуск (course-service)

1. Установите менеджер пакетов `uv`:
   ```bash
   pip install uv==0.5.17
   cd course-service
   uv sync --all-groups
   uv run uvicorn src.main:app --host 127.0.0.1 --port 8888 --env-file ".env" --workers 1 --log-level info --no-access-log --log-config log-config.yaml
   ```

Документация Swagger доступна по адресу: http://127.0.0.1:8888/docs

## Запуск тестов
   ```bash
   uv run pytest
   ```

---

## Architectural Decision Records (ADR)

### ADR-001: Выбор архитектуры приложения (`Clean Architecture` + `MVC` в слое представления)

* **Статус:** Принято
* **Контекст:** Микросервис `course-service` предоставляет REST API по OpenAPI-контракту (`FastAPI`), реализует бизнес-правила по курсам, заданиям, сдачам и рецензиям, взаимодействует с хранилищем данных и внешним сервисом проверки (`code-coordinator`). Требуется отделить бизнес-логику от веб-фреймворка и инфраструктуры, обеспечить границы транзакций, гарантированную фиксацию событий и возможность изолированного тестирования сервиса.
* **Рассмотренные альтернативы:**
  * **Clean Architecture** — разделение системы на слои (`Domain`, `Application`, `Infrastructure`, `Presentation`) с направлением зависимостей внутрь и описанием контрактов через `abc.ABC` / `typing.Protocol`.
  * **Hexagonal Architecture (Ports & Adapters)** — близка к Clean Architecture; принцип портов и адаптеров используется для репозиториев и внешних клиентов, однако для явного выделения слоя пользовательских сценариев (`Use Cases`) принята модель Clean Architecture.
  * **Layered Architecture** — в классическом виде создаёт прямую зависимость бизнес-слоя от слоя доступа к данным, что затрудняет замену хранилища и изолированное тестирование.
  * **MVC** — применён исключительно как паттерн **внешнего слоя представления (`Presentation` / `src/web`)**: маршруты FastAPI выступают тонкими контроллерами (`Controller`), Pydantic-схемы — представлением DTO (`View`), а бизнес-логика и доменные правила выносятся в `Use Cases` и `Domain`.
  * **MVP и MVVM** — отклонены, так как ориентированы на stateful UI-интерфейсы и реактивное связывание данных (data binding), что избыточно для stateless JSON REST API.
* **Решение:**
  1. Использовать **Clean Architecture** в качестве основной архитектуры `course-service` (`Domain`, `Application`, `Infrastructure`, `Presentation`).
  2. Слой `Presentation` (`src/web`) организовать по подходу **MVC** (тонкие роутеры-контроллеры + Pydantic-схемы), без бизнес-правил в обработчиках маршрутов.
  3. Инверсию зависимостей реализовать через абстрактные интерфейсы (`abc.ABC` / `typing.Protocol`) для репозиториев, внешнего шлюза, `Unit of Work` и `Transactional Outbox`.
  4. Управление границами транзакций и согласованной записью доменных событий реализовать через паттерны **Unit of Work** и **Transactional Outbox**.
* **Последствия:**
  * Сервис и `Use Cases` можно тестировать изолированно с in-memory/mock-реализациями портов без запуска БД, HTTP-сервера и внешних сервисов.
  * Рост числа модулей и абстракций контролируется принципами **SOLID**, **GRASP**, **DRY**, **KISS**, **YAGNI** и недопущением «классов-комбайнов».

---

### ADR-002: Выбор GoF-паттернов проектирования

* **Статус:** Принято
* **Контекст:** Необходимо определить подходящие GoF-паттерны для реализации `course-service` в рамках Clean Architecture, избегая избыточного проектирования (BDUF) и соблюдая **KISS** / **YAGNI**.
* **Решение:** Принять к использованию 5 ключевых GoF-паттернов:
  1. **Factory Method** — сборка FastAPI-приложения (`create_app`), фабрика проверки ролей (`require_roles`) и фабрики создания `UnitOfWork` / `UseCase` в механизме DI (`Depends`) для подмены инфраструктурных реализаций в проде и тестах.
  2. **Adapter** — инфраструктурные реализации репозиториев, клиента внешнего сервиса (`code-coordinator` с `Semaphore` и таймаутом) и обработчика `Outbox`, адаптирующие конкретные технологии к портам (`ABC` / `Protocol`) слоя Application.
  3. **Facade** — паттерн `Unit of Work`, предоставляющий единый интерфейс границы транзакции и доступа к согласованному набору репозиториев (`courses`, `assignments`, `submissions`, `outbox`).
  4. **Command** — оформление сценариев `Use Case` как отдельных команд с методом `execute(...)` и входными DTO, а также представление отложенных задач в таблице/хранилище `Transactional Outbox`.
  5. **Chain of Responsibility**  — конвейер обработки HTTP-запроса: `CorrelationMiddleware` (`X-Request-ID`) → зависимости проверки JWT и ролей (`get_current_user`, `require_roles`) → контроллер маршрута → централизованные обработчики ошибок (`application/problem+json`).
* **Отклонённые паттерны:** Остальные паттерны GoF (`Builder`, `Prototype`, `Bridge`, `Composite`, `Flyweight`, `Proxy`, `Decorator`, `Iterator`, `Mediator`, `Memento`, `Observer`, `State`, `Strategy`, `Template Method`, `Visitor`, `Interpreter`) на данном этапе не внедряются согласно **KISS** и **YAGNI**.
