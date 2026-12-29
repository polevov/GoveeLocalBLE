# Карточки Lovelace и настройки эффектов

В этой папке сохранены готовые YAML-карточки Home Assistant и сводка настроек эффектов для `govee_local_ble`.

## Файлы

| Файл | Модель | Сущность | Эффекты | Хэши pop-up |
| --- | --- | --- | --- | --- |
| `floor_lamp_r1630.yaml` | `R1630` — Govee Lantern Floor Lamp S | `light.gostinaia_floor_lamp` | 107 (RU) | `#gfl-*` |
| `table_lamp_h6022.yaml` | `H6022` — Govee Table Lamp 2 | `light.lanmy_v_spalne` | 96 (RU) | `#sp-*` |
| `effects_config.yaml` | `R1630` / `H6022` | — | — | Сводка шифрования, префиксов `0xA3` и сервисов |

## Требуемые карточки из Маркетплейса / HACS

- `custom:mushroom-chips-card` (Mushroom)
- `custom:bubble-card` (Bubble Card; `button_type: name` убран из pop-up, чтобы не вызывал ошибку валидации)
- `custom:button-card` (Button Card)

## Как вставить карточку

1. Откройте дашборд в Home Assistant → **Редактировать → Добавить карточку → Вручную**.
2. Вставьте содержимое `floor_lamp_r1630.yaml` или `table_lamp_h6022.yaml` целиком и сохраните.
3. При необходимости обновите локальный кэш сцен сервисом `govee_local_ble.fetch_scenes` (`translate_ru: true`).
