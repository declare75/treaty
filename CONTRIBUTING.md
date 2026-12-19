# Ветки и релизы Treaty

`develop` — общая разработка. `master` — проверенные релизы. Исходная `main` сохранена для истории.

## Изменение

```bash
git fetch origin
git switch develop
git pull --ff-only origin develop
git switch -c feature/lesson-timer
# После правок и локальных проверок:
git add -p
git commit -m "Уточнить таймер урока"
git push -u origin feature/lesson-timer
```

Для новых файлов используйте `git add <путь>`. Создайте pull request из рабочей ветки **в `develop`**. После `Treaty checks` и проверки изменений объедините его. Для небольших изменений допустима работа прямо в `develop`.

## Релиз

1. Проверьте зелёный статус `develop` и [откройте PR из develop в master](https://github.com/declare75/treaty/compare/master...develop?expand=1).
2. Укажите изменения, миграции и действия при обновлении. Дождитесь `Treaty checks`. Для `master` проверка принимает только ветку `develop` этого репозитория.
3. Используйте **Create a merge commit**. Не удаляйте `develop`. После релиза синхронизируйте ветку:

```bash
git fetch origin
git switch develop
git pull --ff-only origin develop
git merge --ff-only origin/master
git push origin develop
```

Если ветки разошлись, объедините `master` в `develop` обычным PR. Не используйте force push.

## Настройка владельцем

В [Settings → General](https://github.com/declare75/treaty/settings) выберите `master` как Default branch. В [Rules → Rulesets](https://github.com/declare75/treaty/settings/rules) выберите **New ruleset → Import a ruleset** и загрузите [правило master](.github/master.ruleset.json). Проверьте статус **Active**, ветку `master` и обязательную проверку `Treaty checks`.

Workflow запускает проверки на push и PR. Блокировку прямого push, удаления и принудительного обновления обеспечивает активное правило GitHub, а не файл в Git.
