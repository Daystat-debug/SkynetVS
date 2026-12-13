# SkynetVS · Desktop B для Windows

Локальный помощник с Qt, голосовым вводом, собственной обучаемой NLU, таймером, напоминанием, памятью, чатом и адаптерами Windows. Ветка `codex/architecture-v2` предназначена для независимой проверки. **Паритет с Desktop Lab 0.8.9 неполный.** Не подключайте рабочий профиль. Действия Windows настоящие.

[Передача работы](docs/project/README.md) · [Реестр задач](docs/project/backlog.md) · [Аудит](docs/desktop/README.md) · [Функции](docs/desktop/parity.md) · [Стенд](docs/desktop/run.md) · [Модели](docs/desktop/models.md)

~~~powershell
$py = 'D:\SkynetVS-Lab\desktop-089\env\Scripts\python.exe'
& $py -I -B -X utf8 sv.py --help
& $py -I -B -X utf8 sv.py doctor
& $py -I -B -X utf8 sv.py evidence
~~~

На подготовленном стенде `sv.py start --profile desk-demo` открывает интерфейс из исходников. Для проверки конкретного EXE используйте `verify` и `probe` с [внешним отпечатком](docs/desktop/run.md).
