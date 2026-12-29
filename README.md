# Govee Local BLE

![Govee Local BLE](custom_components/govee_local_ble/brand/icon.png)

Локальная интеграция для **Home Assistant** для управления лампами **Govee** по Bluetooth LE напрямую через штатный **ESPHome Bluetooth Proxy** (без облака Govee, без HACS-надстроек вроде Pyscript и без правок YAML на ESP32).

Проверено на моделях:
- **`H6022` — Govee Table Lamp 2** — 96 сцен (все переведены на русский)
- **`R1630` — Govee Lantern Floor Lamp S** — 107 сцен (все переведены на русский)
- **`H1630` — Govee Lantern Floor Lamp** — 107 сцен (все переведены на русский)

## Что умеет
- Автоматическое обнаружение ламп через `bluetooth_proxy` (`esp32_ble_tracker:` + `bluetooth_proxy: active: true`)
- Включение/выключение, яркость и цвет RGB (`0x0D` для RGBIC / `0x02` для классических моделей)
- **Автозагрузка официальных сцен** при первом добавлении лампы (без логина и ключа API, как в `govee2mqtt`, с заголовком `AppVersion: 6.4.01`)
- Поставка **без встроенных файлов сцен** — каждая модель скачивает и кэширует `scenes_<SKU>.json` локально и дальше работает полностью офлайн
- Встроенный **русский перевод** всех названий сцен и интерфейса
- Фоновый опрос статуса вкл/выкл и яркости каждые 2 минуты (`0xAA 0x01` / `0xAA 0x04` через notify `...2b10`)
- Иконки сущностей (`mdi:lamp` для `H6022`, `mdi:floor-lamp` для `R1630`) и локальные иконки `brand/icon.png` (Home Assistant 2026.3+)
- Поддержка любого количества ламп — ESP32 подключается только на момент отправки команды и сразу освобождает BLE-слот

## Установка через Маркетплейс (HA 2026.11+) / HACS

В **Home Assistant 2026.11+** HACS встроен прямо в систему как **Маркетплейс** (репозиторий по-прежнему использует `hacs.json` в корне).

1. Откройте **Настройки → Маркетплейс → ⋮ → Пользовательские репозитории** (в старых версиях HA: **HACS → Интеграции → ⋮ → Пользовательские репозитории**).
2. Вставьте ссылку на этот GitHub-репозиторий, выберите категорию **Интеграция** и нажмите **Добавить**.
3. Найдите **Govee Local BLE** в списке, нажмите **Установить** и **перезапустите Home Assistant**.
4. Версия берётся напрямую из `"version"` в `custom_components/govee_local_ble/manifest.json`: при push изменений в `custom_components/govee_local_ble/` или `hacs.json` workflow `.github/workflows/release.yml` **не меняет файлы и не делает коммитов**, а только создаёт GitHub Release `v<version>` (если такого тега ещё нет), чтобы Маркетплейс показал обновление.
   - Убедитесь в настройках репозитория GitHub: **Settings → Actions → General → Workflow permissions → Read and write permissions**.

## Ручная установка

1. Скопируйте папку `custom_components/govee_local_ble` в `/config/custom_components/govee_local_ble/`.
2. **Полностью перезапустите** Home Assistant.

## Настройка

1. На плате ESP32 достаточно стандартного универсального конфига:
   ```yaml
   esp32_ble_tracker:

   bluetooth_proxy:
     active: true
   ```
   В `esp32-c5.yaml` ничего специально для Govee добавлять не нужно.
2. Перейдите в **Настройки → Устройства и службы**. Найденные лампы `H6022` / `R1630` появятся автоматически — нажмите **Настроить** (или добавьте вручную через **Добавить интеграцию → Govee Local BLE**).
3. В окне добавления можно выбрать модель (`H6022` / `R1630`), формат RGB-пакета (`RGBIC 0x0D`), шкалу яркости (`0–100%` / `0–255`) и опрос статуса.
4. При первом запуске интеграция сама скачает сцены и сохранит их в `/config/custom_components/govee_local_ble/scenes_<SKU>.json` на русском языке.

## Сервисы

- `govee_local_ble.fetch_scenes` — скачать или обновить сцены с `app2.govee.com` без логина и ключа API:
  ```yaml
  action: govee_local_ble.fetch_scenes
  data:
    sku: R1630          # необязательно: пусто = все добавленные модели
    translate_ru: true  # переводить названия на русский
  ```
- `govee_local_ble.reload_scenes` — перечитать локальные файлы `scenes_*.json` без перезапуска Home Assistant.

## Карточки Lovelace и настройки эффектов

Готовые карточки для дашборда Home Assistant сохранены в папке [`dashboards/`](dashboards/README.md):

- [`dashboards/floor_lamp_r1630.yaml`](dashboards/floor_lamp_r1630.yaml) — `R1630` (`light.gostinaia_floor_lamp`, 107 русских сцен, хэши `#gfl-*`)
- [`dashboards/table_lamp_h6022.yaml`](dashboards/table_lamp_h6022.yaml) — `H6022` (`light.lanmy_v_spalne`, 96 русских сцен, хэши `#sp-*`)
- [`dashboards/effects_config.yaml`](dashboards/effects_config.yaml) — сводка настроек эффектов (шифрование v1/v2, префиксы `0xA3`, сервисы)

### Требуемые карточки из Маркетплейса / HACS

- `custom:mushroom-chips-card` (**Mushroom**)
- `custom:bubble-card` (**Bubble Card**)
- `custom:button-card` (**Button Card**)

### Как добавить карточку

1. Откройте дашборд в Home Assistant → **Редактировать → Добавить карточку → Вручную**.
2. Вставьте содержимое `floor_lamp_r1630.yaml` или `table_lamp_h6022.yaml` целиком и сохраните.
3. При необходимости замените `entity_id` на имя вашей лампы или группы.

Нюансы:
- У каждой карточки свои уникальные хэши pop-up (`#gfl-*` для торшера и `#sp-*` для ламп в спальне), чтобы окна не конфликтовали на одном дашборде.
- Параметр `button_type: name` убран из блоков `custom:bubble-card` (`pop-up`), чтобы избежать ошибки валидации в новых версиях Bubble Card.
- В карточках используются точные русские названия из `effect_list`, а музыкальные эффекты `Music: *` исключены, так как их нет в библиотеках `R1630` и `H6022`.

## Интеграция с Яндекс (Умный дом Яндекса / Алиса)

Для проброса эффектов через [`yandex_smart_home`](https://docs.yaha-cloud.ru/) необходимо сопоставить фиксированные ключи сцен Яндекса с точными **русскими** названиями эффектов из `effect_list` (значения указываются **списком** `["..."]`).

Добавьте в `configuration.yaml` (пример для `R1630` и `H6022`):

```yaml
yandex_smart_home:
  entity_config:
    light.gostinaia_floor_lamp:  # R1630
      type: light
      name: "Floor lamp"
      modes:
        scene:
          reading: ["Чтение"]
          party: ["Вечеринка"]
          night: ["Ночь"]
          sunset: ["Закат"]
          sunrise: ["Рассвет"]
          ocean: ["Глубокое море"]
          alarm: ["Гроза"]
          candle: ["Свет свечи"]
          dinner: ["Ужин"]
          fantasy: ["Страна грёз"]
          garland: ["Рождество"]
          jungle: ["Лес"]
          movie: ["Переливы света"]
          neon: ["Радуга"]
          rest: ["Отдых"]
          romance: ["Романтика"]
          siren: ["Сирена"]
          alice: ["Северное сияние"]

    light.spalnia_table_lamp_1:  # H6022 (для второй лампы продублируйте блок)
      type: light
      name: "Table Lamp 1"
      modes:
        scene:
          reading: ["Чтение"]
          party: ["Радостный"]
          night: ["Ночь"]
          sunset: ["Закат"]
          sunrise: ["Рассвет"]
          ocean: ["Океан"]
          alarm: ["Вспышка"]
          candle: ["Огонь"]
          dinner: ["Ароматы кухни"]
          fantasy: ["Страна грёз"]
          garland: ["Рождество"]
          jungle: ["Лес"]
          movie: ["Градиент"]
          neon: ["Радуга"]
          rest: ["Успокаивающий"]
          romance: ["День святого Валентина"]
          siren: ["Сердцебиение"]
          alice: ["Северное сияние"]
```

После правки `configuration.yaml`:
1. Полностью перезапустите Home Assistant (или перезагрузите YAML `yandex_smart_home`).
2. В приложении **«Дом с Алисой»** откройте настройки привязанного навыка/интеграции и нажмите **«Обновить список устройств»** (простое обновление свайпом вниз не подтягивает новые сцены).

Ограничения и частые проблемы:
- Протокол Яндекса (`color_setting.scene`) поддерживает **только 18 стандартных сцен** — вывести все 96/107 эффектов в карточку лампы нельзя; дополнительные эффекты можно запускать через отдельные скрипты Home Assistant.
- Если часть из 18 сцен не появилась, проверьте атрибут `effect_list` в **Инструментах разработчика → Состояния** (должны быть русские названия; если там английские — вызовите `govee_local_ble.fetch_scenes` с `translate_ru: true`) и журнал HA на строки `Unsupported mode`.

## Диагностика

Если интеграция не появилась или лампа не отвечает, проверьте папку и журнал:

```bash
ls -la /config/custom_components/govee_local_ble/
ha core logs | grep -iE "govee_local_ble|bleak|bluetooth_proxy" | tail -n 30
```
