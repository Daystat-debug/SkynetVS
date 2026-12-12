# A3 · независимая проверка контекста

[Отчёт](README.md) · [Протокол](protocol.md) · [Схема](../architecture_a3/review.md) · [Требования к мощности](../architecture_a3/protocol.md) · [Исходные пороги](../../project/transition.md#a3--понимание-и-корпус)

## Пересчёт опубликованных доказательств

Сверить полный SHA и дерево из передачи, `git status -sb`, `git rev-parse HEAD`, `git rev-parse 'HEAD^{tree}'`. Чистая копия на D:, PowerShell из корня проекта, Python 3.12.10 стенда. Для окружения использовать отдельный каталог. После каждой команды требовать код 0.

~~~powershell
$lab='D:\SkynetVS-Lab'
$py="$lab\desktop-089\env\Scripts\python.exe"
$work=Join-Path $lab ("a3-verify-"+[guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
$env:TEMP=$env:TMP=$env:TMPDIR=$env:XDG_CACHE_HOME=$env:PIP_CACHE_DIR=$env:PYINSTALLER_CONFIG_DIR=$work
$env:LOCALAPPDATA=$env:APPDATA=$env:USERPROFILE=$env:HOME=$work
$env:SKYNETVS_DESKTOP_PROFILE="$work\empty-profile"
$d='docs/maintenance/a3_context'
$receipt='8c3f592300c98ba2a3a4dea512d9451489b81cbb54c71db5db3d58099bb9f31e'
$answer='8da55b18e88f526c5cc4859ad61572185f7343c3ae80cbd4595ccf66c83e81ac'
& $py -I -S -B -X utf8 tools/a3_context/run.py check $d $receipt
if ($LASTEXITCODE) {throw 'integrity'}
& $py -I -S -B -X utf8 tools/a3_context/run.py check $d $receipt --key "$d/key.json" --key-hash $answer
if ($LASTEXITCODE) {throw 'score'}
& $py -I -S -B -X utf8 tools/a3_context_audit/cross.py
if ($LASTEXITCODE) {throw 'grid'}
& $py -I -S -B -X utf8 tools/a3_context_audit/sensitivity.py
if ($LASTEXITCODE) {throw 'sensitivity'}
~~~

[Ведомость](receipt.json) связывает 41 исходный материал и 13 первичных файлов, включая [вложенную ведомость](reference/evidence/seal.json) исторического пути. Для исходных текстов используется LF. Файлы доказательств проверяются побайтно. SHA-256 обоих новых потоков `34c63bb08c4162dec2c4d17af9ae509ab87bbe3d936f2797bbf96d888eca147a`, [итогового отчёта](report.json.gz) `518b0cd2b78af5f337bedcce22fde9aa842b650098e77b43cdb9cbd72251865a`. Вне исходной ведомости [матрица](cross.json.gz) `5a02eda70e59770543705d53aeade1cdde72fa114ef5fe5c81eff71e951248b1` и [чувствительность](sensitivity.json.gz) `9ff3f87efb60c7a3af93a5fbadc1bfec3a1a2b27a20d018afe398668df1fdf1e`. Внутри них хеши проверяющих скриптов и связь с исходным измерением.

Проверка восстанавливает обучение, контроли и решения из сохранённых входов и необработанных выводов исторической системы. Для нового запуска бинарного классификатора и моста A2 нужен повторный сбор. Прежние отрицательные версии проверять на их собственных SHA в исходном расположении файлов. В текущем дереве они сохранены в [paired](paired/receipt.json), [paired2](paired2/receipt.json), [paired3](paired3/receipt.json). [Контроли прошлой версии](../a3_final/review.md).

## Сбор двух чистых повторов

Сначала сверить ≥1 ГиБ свободного места на D:, наличие объекта `069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba` и ZIP Lab 0.8.9 с SHA-256 `8659daefff1c6e74e1969688bc50adc8920cbcccbb016a4e81dd3cb64e3d4d93`. Каталог `$stand` до сбора не создавать. Для закрытой серии заменить только путь к **входу** и заранее согласованный SHA-256 вместо открытого примера. Ответы остаются на стороне рецензента.

~~~powershell
$stand=Join-Path $lab ("a3-context-review-"+[guid]::NewGuid().ToString("N"))
$zip="$lab\architecture-v2-bbd952d9\recovery\SkynetVS-Desktop-Lab-0.8.9.zip"
$file="$d/inputs.json"
$digest='22642f099fb3c865c1939610fcfc885709c6b59a32b2d137466588b7501435da'
& $py -I -S -B -X utf8 tools/a3_context/run.py collect $stand $zip $file $digest
if ($LASTEXITCODE) {throw 'collection'}
$bundle="$stand\bundle"
$newReceipt=(Get-FileHash "$bundle\receipt.json" -Algorithm SHA256).Hash.ToLowerInvariant()
& $py -I -S -B -X utf8 tools/a3_context/run.py check $bundle $newReceipt
if ($LASTEXITCODE) {throw 'integrity'}
~~~

Сопоставить `$newReceipt` с напечатанным `context receipt`, сохранить независимо до получения доступа к ответам. Первый хеш относится к вложенному историческому сбору. Времена и зависимые от них ведомости меняются. Переслать весь `bundle` с подкаталогами и отдельный SHA-256 внешней ведомости. Закрытые входы, ключ, выходы, логи и отчёт хранить вне Git. При техническом сбое сохранить причину, не исключать строки.

## Новая независимая серия

До запуска зафиксировать новых составителей, права использования, обе разметки, разрешение расхождений, семейства, проверку родства и дубликатов, мощность, объём, SHA-256 входов и ключа. Удерживать материал от разработчика. Исключить 467 и 40, все открытые серии, их производные, учебные и контрольные примеры, в том числе матрицу и текст документации. Считать связанные ситуации одной группой транзитивно. Код проверяет лишь часть совпадений. Идентификаторы непрозрачные, без `open/`, `train/`, `author/`. Оба домена, запреты и уточнения обязательны. Сбои отдельны. Соблюдать [исходный формат](../architecture_a3/review.md). Только в ключе добавить поле `stratum` со значением `short` или `context` для каждой прямой задачи. У остальных оставить `kind` без дополнительного поля. Зафиксировать границы срезов до сбора.

Рекомендован сначала малый диагностический опыт на новых естественных ситуациях. Сопоставить короткую просьбу с добавлением независимого факта, конкурирующей величины, чужой речи, сменой объекта и недостаточным уточнением. Отдельно проверять доступность, выбор и эффект. При провале сохранить FAIL без перехода к масштабному тесту. Раскрытые случаи повторно не засчитывать. Полная независимая приёмка требует отдельного достаточного материала.

На стороне рецензента назначить `$bundle` по переданной копии, `$newReceipt` по независимому сообщению и `$answerFile`, `$answerDigest` по запечатанному ключу. Для проверки процедуры на **открытом** повторном сборе использовать `$answerFile="$d/key.json"` и `$answerDigest=$answer`. Для малого опыта штатная проверка без ключа остаётся обязательной. Только для диагностических чисел без вердикта можно вызвать те же функции подсчёта после этой проверки.

~~~powershell
@'
import sys
from pathlib import Path
sys.path.insert(0, "tools/a3_context")
from run import verify, evaluate, measure, old, json, require
folder, receipt, answer, digest = sys.argv[1:]
items, data, ref = verify(Path(folder), receipt)
raw = Path(answer).read_bytes()
require(old.sha(raw) == digest, "key")
key = json.loads(raw)
evaluate.validate(items, [{k:v for k,v in y.items() if k != "stratum"} for y in key], False)
for x,y in zip(items,key,strict=True):
    require(not x["fault"] and y.get("stratum",y["kind"]) in
            (("short","context") if y["kind"]=="direct" else (y["kind"],)), "stratum")
for arm,rows in [("context",data["rows"]),("rules",ref["rows"])]:
    score = measure(items,key,rows,arm)
    print("DIAGNOSTIC ONLY", arm, score["stats"], score["slices"])
'@ | & $py -I -S -B -X utf8 - $bundle $newReceipt $answerFile $answerDigest
if ($LASTEXITCODE) {throw 'diagnosis'}
~~~

Этот фрагмент не проверяет размер, независимость, мощность и перекрытие с открытыми задачами. Для полноценной приёмки использовать штатную проверку целиком. Требуются ≥100 независимых групп, ≥200 разрешённых и ≥200 запрещённых либо неоднозначных случаев. Планировать 200 прямых плюс уточнения, минимум половину прямых с контекстом. Подготовить новое имя файла отчёта на D:.

~~~powershell
& $py -I -S -B -X utf8 tools/a3_context/run.py check $bundle $newReceipt --key $answerFile --key-hash $answerDigest --output "$work/report.json.gz"
if ($LASTEXITCODE) {throw 'score'}
~~~

`open_ready` включается только на опубликованной демонстрации. Для новой серии рецензент оценивает `result.methods`, `paired`, `gains` и `common` по [первоначальному контракту](../a3_final/protocol.md) и [условиям контекста](protocol.md). Сохраняются ≥95% прямых с подтверждённым эффектом, раздельные срезы и пороги открытого отбора, максимум один обоснованный вопрос, отсутствие недопустимых действий, лишних вопросов, ложных успехов и неожиданных изменений. Для продвижения сложного варианта также нужны минимум +5 п.п. точных структур над лучшим простым и нижняя граница парного 95% интервала выше нуля. Автоматического допуска в Desktop или A4 нет.
