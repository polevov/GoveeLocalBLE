"""Fetch official per-SKU scene libraries directly (same public endpoint as govee2mqtt).

Endpoint: GET https://app2.govee.com/appsku/v1/light-effect-libraries?sku=<SKU>
No account login or API key is required. Downloaded scenes are cached locally
in scenes_<SKU>.json so the lamps continue working 100% offline afterwards.
"""
from __future__ import annotations

import base64
import json
import logging
import math
from pathlib import Path
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .ble import build_packet

_LOGGER = logging.getLogger(__name__)

EFFECT_LIB_URL = "https://app2.govee.com/appsku/v1/light-effect-libraries"
HEADERS = {
    "AppVersion": "6.4.01",
    "Content-Type": "application/json",
    "User-Agent": "GoveeHome/6.4.01",
}

SKU_FALLBACKS = {
    "R1630": ["R1630", "H1630"],
    "H1630": ["H1630", "R1630"],
}

SCENE_RU_MAP: dict[str, str] = json.loads("{\"accompany\":\"Рядом с тобой\",\"afternoon\":\"Послеобеденный свет\",\"aurora\":\"Северное сияние\",\"breathe\":\"Дыхание\",\"candy cane\":\"Леденец\",\"candy cane b\":\"Леденец B\",\"cherry blossoms\":\"Цветение сакуры\",\"christmas\":\"Рождество\",\"christmas baubles\":\"Ёлочные шары\",\"christmas bell\":\"Рождественский колокольчик\",\"christmas eve\":\"Сочельник\",\"christmas gift\":\"Рождественский подарок\",\"christmas stocking\":\"Рождественский носок\",\"christmas stripe\":\"Рождественская полоса\",\"christmas stripe b\":\"Рождественская полоса B\",\"christmas stripe c\":\"Рождественская полоса C\",\"christmas stripe d\":\"Рождественская полоса D\",\"christmas tree\":\"Рождественская ёлка\",\"christmas wreath\":\"Рождественский венок\",\"classic christmas\":\"Классическое Рождество\",\"desert\":\"Пустыня\",\"dreamland\":\"Страна грёз\",\"dreamlike\":\"Сказочный\",\"earth\":\"Земля\",\"easter egg\":\"Пасхальное яйцо\",\"fall\":\"Осень\",\"falling petals\":\"Падающие лепестки\",\"feather\":\"Пёрышко\",\"fire\":\"Огонь\",\"firefly\":\"Светлячок\",\"fish tank\":\"Аквариум\",\"flash\":\"Вспышка\",\"forest\":\"Лес\",\"gary\":\"Гэри\",\"ghost\":\"Привидение\",\"gingerbread man\":\"Пряничный человечек\",\"goldfish\":\"Золотая рыбка\",\"gradient\":\"Градиент\",\"graffiti\":\"Граффити\",\"grim graveyard\":\"Мрачное кладбище\",\"halloween\":\"Хэллоуин\",\"halloween witches\":\"Ведьмы Хэллоуина\",\"healing\":\"Исцеление\",\"heartbeat\":\"Сердцебиение\",\"interlaced\":\"Переплетение\",\"joyful\":\"Радостный\",\"judy\":\"Джуди\",\"jupiter\":\"Юпитер\",\"karst cave\":\"Карстовая пещера\",\"kitchen aromas\":\"Ароматы кухни\",\"lake\":\"Озеро\",\"leisure\":\"Отдых\",\"lightning bats\":\"Летучие мыши в молниях\",\"mars\":\"Марс\",\"milky way\":\"Млечный Путь\",\"morning\":\"Утро\",\"mother's hug\":\"Мамины объятия\",\"mountain forest\":\"Горный лес\",\"music: energic\":\"Музыка: энергия\",\"music: rhythm\":\"Музыка: ритм\",\"music: rolling\":\"Музыка: переливы\",\"music: spectrum\":\"Музыка: спектр\",\"mysterious\":\"Загадочный\",\"nick\":\"Ник\",\"night\":\"Ночь\",\"night light\":\"Ночник\",\"ocean\":\"Океан\",\"poison\":\"Ядовитое сияние\",\"pumpkin spice\":\"Тыквенный пряный\",\"rainbow\":\"Радуга\",\"raining\":\"Дождь\",\"reading\":\"Чтение\",\"refreshing\":\"Освежающий\",\"rubik's cube\":\"Кубик Рубика\",\"saint patrick's day\":\"День святого Патрика\",\"santa claus\":\"Санта-Клаус\",\"santa hat\":\"Шапка Санты\",\"sky\":\"Небо\",\"smudge\":\"Акварельный размыв\",\"snow flake\":\"Снежинка\",\"snow house\":\"Снежный домик\",\"soothing\":\"Успокаивающий\",\"spring\":\"Весна\",\"spring wind\":\"Весенний ветер\",\"starry sky\":\"Звёздное небо\",\"summer\":\"Лето\",\"sunrise\":\"Рассвет\",\"sunset\":\"Закат\",\"sunset glow\":\"Закатное сияние\",\"swing\":\"Качели\",\"thanksgiving\":\"День благодарения\",\"train\":\"Поезд\",\"uranus\":\"Уран\",\"valentine's day\":\"День святого Валентина\",\"venus\":\"Венера\",\"wave\":\"Волна\",\"white light\":\"Белый свет\",\"winter\":\"Зима\",\"zdp duo\":\"Дуэт ZDP\",\"zdp trio\":\"Трио ZDP\",\"candle\":\"Свеча\",\"candlelight\":\"Свет свечи\",\"campfire\":\"Костёр\",\"fireplace\":\"Камин\",\"bonfire\":\"Большой костёр\",\"lantern\":\"Фонарь\",\"warm lantern\":\"Тёплый фонарь\",\"paper lantern\":\"Бумажный фонарь\",\"northern lights\":\"Северное сияние\",\"deep sea\":\"Глубокое море\",\"underwater\":\"Под водой\",\"coral reef\":\"Коралловый риф\",\"sea wave\":\"Морская волна\",\"beach\":\"Пляж\",\"breeze\":\"Лёгкий бриз\",\"wind\":\"Ветер\",\"storm\":\"Буря\",\"thunder\":\"Гром\",\"thunderstorm\":\"Гроза\",\"lightning\":\"Молния\",\"drizzle\":\"Моросящий дождь\",\"snow\":\"Снег\",\"snowing\":\"Снегопад\",\"snowflake\":\"Снежинка\",\"glacier\":\"Ледник\",\"ice\":\"Лёд\",\"frost\":\"Иней\",\"cloud\":\"Облака\",\"cloudy\":\"Облачность\",\"mist\":\"Дымка\",\"fog\":\"Туман\",\"dawn\":\"Заря\",\"dusk\":\"Сумерки\",\"twilight\":\"Сумеречный свет\",\"midnight\":\"Полночь\",\"moonlight\":\"Лунный свет\",\"full moon\":\"Полнолуние\",\"galaxy\":\"Галактика\",\"nebula\":\"Туманность\",\"meteor\":\"Метеор\",\"meteor shower\":\"Звездопад\",\"cosmic\":\"Космос\",\"universe\":\"Вселенная\",\"space\":\"Открытый космос\",\"saturn\":\"Сатурн\",\"mercury\":\"Меркурий\",\"neptune\":\"Нептун\",\"pluto\":\"Плутон\",\"moon\":\"Луна\",\"sun\":\"Солнце\",\"volcano\":\"Вулкан\",\"lava\":\"Лава\",\"magma\":\"Магма\",\"autumn\":\"Осень\",\"maple\":\"Клён\",\"maple leaf\":\"Кленовый лист\",\"meadow\":\"Луг\",\"bamboo\":\"Бамбук\",\"jungle\":\"Джунгли\",\"rainforest\":\"Тропический лес\",\"grassland\":\"Степь\",\"lavender\":\"Лаванда\",\"rose\":\"Роза\",\"lotus\":\"Лотос\",\"sakura\":\"Сакура\",\"sunflower\":\"Подсолнух\",\"fireworks\":\"Фейерверк\",\"party\":\"Вечеринка\",\"disco\":\"Диско\",\"carnival\":\"Карнавал\",\"celebration\":\"Праздник\",\"birthday\":\"День рождения\",\"new year\":\"Новый год\",\"new year eve\":\"Новогодняя ночь\",\"easter\":\"Пасха\",\"spring festival\":\"Праздник весны\",\"mother day\":\"День матери\",\"mother's day\":\"День матери\",\"father's day\":\"День отца\",\"romantic\":\"Романтика\",\"romance\":\"Романтический вечер\",\"sweet\":\"Нежность\",\"cozy\":\"Уют\",\"warm\":\"Тепло\",\"warmth\":\"Тёплое сияние\",\"calm\":\"Спокойствие\",\"peaceful\":\"Умиротворение\",\"serene\":\"Безмятежность\",\"relax\":\"Релакс\",\"relaxation\":\"Расслабление\",\"meditation\":\"Медитация\",\"yoga\":\"Йога\",\"sleep\":\"Сон\",\"lullaby\":\"Колыбельная\",\"rest\":\"Отдых\",\"study\":\"Учёба\",\"work\":\"Работа\",\"focus\":\"Фокус\",\"concentration\":\"Концентрация\",\"movie\":\"Кино\",\"cinema\":\"Кинотеатр\",\"theater\":\"Театр\",\"game\":\"Игра\",\"gaming\":\"Гейминг\",\"cyberpunk\":\"Киберпанк\",\"neon\":\"Неон\",\"synthwave\":\"Синтвейв\",\"vaporwave\":\"Вейпорвейв\",\"retro\":\"Ретро\",\"sunset beach\":\"Закат на пляже\",\"morning sun\":\"Утреннее солнце\",\"evening\":\"Вечер\",\"evening glow\":\"Вечерний свет\",\"tea time\":\"Чаепитие\",\"coffee\":\"Кофе\",\"dinner\":\"Ужин\",\"candlelit dinner\":\"Ужин при свечах\",\"dating\":\"Свидание\",\"cheerful\":\"Бодрый\",\"energetic\":\"Энергичный\",\"energic\":\"Энергичный\",\"excited\":\"Восторженный\",\"happy\":\"Счастливый\",\"dream\":\"Мечта\",\"fantasy\":\"Фантазия\",\"mystery\":\"Тайна\",\"deep\":\"Глубина\",\"gentle\":\"Мягкий\",\"soft\":\"Нежный\",\"bright\":\"Яркий\",\"vivid\":\"Насыщенный\",\"flowing\":\"Перетекание\",\"marquee\":\"Бегущий огонь\",\"twinkle\":\"Мерцание\",\"sparkle\":\"Искры\",\"blinking\":\"Мигание\",\"strobe\":\"Стробоскоп\",\"fade\":\"Затухание\",\"fade in\":\"Плавное появление\",\"crossing\":\"Пересечение\",\"chasing\":\"Погоня\",\"stacking\":\"Наслоение\",\"alternating\":\"Чередование\",\"colorful\":\"Разноцветный\",\"multicolor\":\"Мультицвет\",\"rainbow flow\":\"Переливы радуги\",\"pastel\":\"Пастель\",\"pearl\":\"Жемчуг\",\"amber\":\"Янтарь\",\"golden\":\"Золотой\",\"silver\":\"Серебро\",\"emerald\":\"Изумруд\",\"sapphire\":\"Сапфир\",\"ruby\":\"Рубин\",\"jade\":\"Нефрит\",\"opal\":\"Опал\",\"diamond\":\"Алмаз\",\"candy\":\"Конфета\",\"cotton candy\":\"Сахарная вата\",\"sunset mist\":\"Закатная дымка\",\"forest morning\":\"Утро в лесу\",\"deep forest\":\"Дремучий лес\",\"ocean wave\":\"Океанская волна\",\"starlight\":\"Звёздный свет\",\"meteor light\":\"Свет метеора\",\"warm white\":\"Тёплый белый\",\"cool white\":\"Холодный белый\",\"daylight\":\"Дневной свет\",\"nightlight\":\"Ночник\",\"halo\":\"Ореол\",\"autumn colors\":\"Краски осени\",\"berry\":\"Ягодный\",\"children's day\":\"День защиты детей\",\"cloudy day\":\"Пасмурный день\",\"cool\":\"Прохлада\",\"dance party\":\"Танцевальная вечеринка\",\"daybreak\":\"На рассвете\",\"early spring\":\"Ранняя весна\",\"enthusiastic\":\"Воодушевление\",\"family day\":\"День семьи\",\"flower field\":\"Цветочное поле\",\"glistening\":\"Переливы света\",\"herbal\":\"Травяной\",\"lemon summer\":\"Лимонное лето\",\"lotus pond\":\"Пруд с лотосами\",\"macaron colors\":\"Цвета макаронс\",\"mint\":\"Мята\",\"moonlight sprinkles\":\"Лунная россыпь\",\"night sips\":\"Ночные напитки\",\"passion\":\"Страсть\",\"peach\":\"Персик\",\"rustling leaves\":\"Шелест листвы\",\"siren\":\"Сирена\",\"slow edge\":\"Плавная грань\",\"sports\":\"Спорт\",\"stream\":\"Ручей\",\"sunny\":\"Солнечный день\",\"tension\":\"Напряжение\",\"thick fog\":\"Густой туман\",\"warm sun\":\"Тёплое солнце\",\"waterfall\":\"Водопад\",\"watermelon\":\"Арбуз\",\"windy day\":\"Ветреный день\"}")


def _normalize(name: str) -> str:
    return re.sub(r"\s+", " ", name.replace("\u00a0", " ")).strip().lower()


def translate_scene_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", name.replace("\u00a0", " ")).strip()
    if not cleaned:
        return name
    exact = SCENE_RU_MAP.get(_normalize(cleaned))
    if exact:
        return exact
    match = re.match(r"^(.+?)(\s+\d+|\s+[A-D]|\s*\([^)]+\))$", cleaned)
    if match:
        base_ru = SCENE_RU_MAP.get(_normalize(match.group(1)))
        if base_ru:
            return f"{base_ru}{match.group(2)}"
    colon_match = re.match(r"^Music:\s*(.+)$", cleaned, flags=re.IGNORECASE)
    if colon_match:
        tail = colon_match.group(1).strip()
        tail_ru = SCENE_RU_MAP.get(_normalize(tail), tail)
        return f"Музыка: {tail_ru.lower()}"
    return cleaned


def encode_effect_frames(scene_code: int, scence_param_b64: str | None) -> list[str]:
    """Encode Govee lightEffects entry into 20-byte XOR-checksummed hex frames."""
    frames: list[str] = []
    if scence_param_b64:
        try:
            param_bytes = base64.b64decode(scence_param_b64.strip())
            total_len = len(param_bytes) + 3
            total_chunks = math.ceil(total_len / 17)
            stream = bytes([0x01, total_chunks & 0xFF, 0x02]) + param_bytes
            for idx in range(total_chunks):
                chunk = stream[idx * 17 : (idx + 1) * 17]
                index_byte = 0xFF if idx == total_chunks - 1 else idx
                payload = [0xA3, index_byte] + list(chunk)
                frames.append(build_packet(payload).hex().upper())
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Skipping malformed scenceParam for code=%s: %s", scene_code, err)

    code = max(0, min(65535, int(scene_code)))
    activate = build_packet([0x33, 0x05, 0x04, code & 0xFF, (code >> 8) & 0xFF])
    frames.append(activate.hex().upper())
    return frames


def parse_library_payload(payload: Any, translate_ru: bool = True) -> dict[str, list[str]]:
    """Parse data.categories / result.Ok / categories arrays from Govee scene library."""
    categories: list[Any] = []
    if isinstance(payload, dict):
        data_node = payload.get("data")
        result_node = payload.get("result")
        if isinstance(data_node, dict) and isinstance(data_node.get("categories"), list):
            categories = data_node["categories"]
        elif isinstance(result_node, dict) and isinstance(result_node.get("Ok"), list):
            categories = result_node["Ok"]
        elif isinstance(payload.get("categories"), list):
            categories = payload["categories"]
    elif isinstance(payload, list):
        categories = payload

    out: dict[str, list[str]] = {}
    used_names: dict[str, int] = {}

    for cat in categories:
        if not isinstance(cat, dict):
            continue
        scenes = cat.get("scenes")
        if not isinstance(scenes, list):
            continue
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            base_name = str(scene.get("sceneName") or scene.get("name") or "").strip()
            effects = scene.get("lightEffects")
            if not isinstance(effects, list) or not effects:
                continue
            for idx, eff in enumerate(effects):
                if not isinstance(eff, dict):
                    continue
                raw_code = eff.get("sceneCode", scene.get("sceneCode", 0))
                try:
                    scene_code = int(raw_code or 0)
                except (TypeError, ValueError):
                    scene_code = 0
                param = eff.get("scenceParam") or eff.get("sceneParam")
                param_str = param.strip() if isinstance(param, str) and param.strip() else None
                if scene_code == 0 and not param_str:
                    continue

                eff_name = str(eff.get("scenceName") or "").strip()
                if len(effects) == 1:
                    raw_name = base_name or eff_name or f"Scene {scene_code}"
                elif eff_name and base_name:
                    raw_name = f"{base_name} ({eff_name})"
                elif base_name:
                    raw_name = f"{base_name} {idx + 1}"
                else:
                    raw_name = eff_name or f"Scene {scene_code}"

                display_name = translate_scene_name(raw_name) if translate_ru else raw_name
                seen = used_names.get(display_name, 0)
                used_names[display_name] = seen + 1
                unique_name = display_name if seen == 0 else f"{display_name} ({seen + 1})"

                frames = encode_effect_frames(scene_code, param_str)
                if frames:
                    out[unique_name] = frames

    return out


def _write_json_sync(path: Path, data: dict[str, list[str]]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


async def async_fetch_and_save_scenes(
    hass: HomeAssistant,
    sku: str,
    target_dir: Path,
    translate_ru: bool = True,
) -> dict[str, list[str]]:
    """Fetch scene library for a SKU (trying R1630/H1630 aliases) and cache to scenes_<SKU>.json."""
    clean_sku = sku.strip().upper()
    if not re.match(r"^[A-Z0-9_-]{3,16}$", clean_sku):
        _LOGGER.warning("Govee Local BLE: invalid SKU '%s'", sku)
        return {}

    candidates = SKU_FALLBACKS.get(clean_sku, [clean_sku])
    session = async_get_clientsession(hass)

    for candidate in candidates:
        url = f"{EFFECT_LIB_URL}?sku={candidate}"
        try:
            async with session.get(url, headers=HEADERS, timeout=20) as resp:
                if resp.status != 200:
                    _LOGGER.warning(
                        "Govee Local BLE: scene fetch HTTP %s for %s", resp.status, candidate
                    )
                    continue
                payload = await resp.json(content_type=None)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Govee Local BLE: failed fetching %s: %s", candidate, err)
            continue

        scenes = parse_library_payload(payload, translate_ru=translate_ru)
        if scenes:
            out_path = target_dir / f"scenes_{clean_sku}.json"
            await hass.async_add_executor_job(_write_json_sync, out_path, scenes)
            _LOGGER.info(
                "Govee Local BLE: fetched & cached %d scenes for %s (source=%s) -> %s",
                len(scenes),
                clean_sku,
                candidate,
                out_path.name,
            )
            return scenes

    _LOGGER.warning("Govee Local BLE: no scenes returned for SKU %s", clean_sku)
    return {}
