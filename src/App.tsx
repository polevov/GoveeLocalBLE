import {useMemo, useState} from 'react';
import {
  Check,
  Copy,
  Download,
  FileCode2,
  FolderGit2,
  LayoutGrid,
  RefreshCw,
  Terminal,
  BookOpen,
  Mic,
} from 'lucide-react';
import {
  downloadHaIntegrationZip,
  GOVEE_BLE_ICON_URL,
  INTEGRATION_FILES,
  INTEGRATION_VERSION,
} from './utils/haIntegrationGenerator';

type ActiveTab = 'guide' | 'files';

const ESPHOME_SNIPPET = `esp32_ble_tracker:

bluetooth_proxy:
  active: true`;

const FETCH_SCENES_SNIPPET = `action: govee_local_ble.fetch_scenes
data:
  sku: R1630          # пусто = все добавленные модели
  translate_ru: true  # автоперевод названий на русский`;

const YANDEX_SNIPPET = `yandex_smart_home:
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
          alice: ["Северное сияние"]`;

const SSH_CHECK_SNIPPET = `ls -la /config/custom_components/govee_local_ble/
ha core logs | grep -iE "govee_local_ble|bleak|bluetooth_proxy" | tail -n 30`;

interface CopyButtonProps {
  text: string;
  label?: string;
}

function CopyButton({text, label = 'Копировать'}: CopyButtonProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Fallback ignored inside restricted iframes
    }
  };

  return (
    <button
      type="button"
      onClick={handleCopy}
      className="inline-flex items-center gap-1.5 rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 text-xs font-medium text-[#D6DBE3] transition-colors hover:border-white/20 hover:bg-white/[0.08] cursor-pointer"
    >
      {copied ? (
        <>
          <Check className="h-3.5 w-3.5 text-emerald-400" />
          <span className="text-emerald-300">Скопировано</span>
        </>
      ) : (
        <>
          <Copy className="h-3.5 w-3.5 text-[#8E96A4]" />
          <span>{label}</span>
        </>
      )}
    </button>
  );
}

interface CodeBlockProps {
  code: string;
  language?: string;
}

function CodeBlock({code, language}: CodeBlockProps) {
  return (
    <div className="overflow-hidden rounded-lg border border-white/[0.08] bg-[#0A0C10]">
      <div className="flex items-center justify-between border-b border-white/[0.06] bg-white/[0.02] px-3.5 py-2">
        <span className="font-mono text-[11px] uppercase tracking-wider text-[#7D8594]">
          {language || 'code'}
        </span>
        <CopyButton text={code} />
      </div>
      <pre className="overflow-x-auto p-3.5 font-mono text-[13px] leading-relaxed text-[#E3E7EE]">
        <code>{code}</code>
      </pre>
    </div>
  );
}

export function App() {
  const [activeTab, setActiveTab] = useState<ActiveTab>('guide');
  const [selectedPath, setSelectedPath] = useState(INTEGRATION_FILES[0].path);
  const [downloading, setDownloading] = useState(false);

  const selectedFile = useMemo(
    () => INTEGRATION_FILES.find((file) => file.path === selectedPath) ?? INTEGRATION_FILES[0],
    [selectedPath],
  );

  const integrationGroup = useMemo(
    () => INTEGRATION_FILES.filter((file) => file.group === 'integration'),
    [],
  );

  const repositoryGroup = useMemo(
    () => INTEGRATION_FILES.filter((file) => file.group === 'repository'),
    [],
  );

  const handleDownload = async () => {
    setDownloading(true);
    try {
      await downloadHaIntegrationZip();
    } finally {
      window.setTimeout(() => setDownloading(false), 300);
    }
  };

  return (
    <div className="min-h-screen bg-[#0C0E12] text-[#EDF0F4]">
      <header className="border-b border-white/[0.08] bg-[#101319]/90 backdrop-blur-md">
        <div className="mx-auto max-w-5xl px-5 py-6 sm:px-8">
          <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-4">
              <img
                src={GOVEE_BLE_ICON_URL}
                alt="Govee Local BLE"
                className="h-14 w-14 shrink-0 rounded-2xl border border-white/10 shadow-lg shadow-amber-500/10"
              />
              <div>
                <div className="flex flex-wrap items-baseline gap-2.5">
                  <h1 className="font-display text-2xl font-semibold tracking-tight text-white">
                    Govee Local BLE
                  </h1>
                  <span className="font-mono text-xs text-amber-400">
                    v{INTEGRATION_VERSION}
                  </span>
                  <span className="text-xs text-[#7D8594]">
                    Home Assistant · Marketplace
                  </span>
                </div>
                <p className="mt-1 text-sm text-[#9AA3B2]">
                  Локальное управление лампами Govee через ESPHome Bluetooth Proxy с автозагрузкой сцен на русском языке
                </p>
              </div>
            </div>

            <button
              type="button"
              onClick={handleDownload}
              disabled={downloading}
              className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-amber-500 px-4 py-2.5 text-sm font-semibold text-[#111317] transition-colors hover:bg-amber-400 disabled:opacity-60 cursor-pointer"
            >
              <Download className="h-4 w-4" />
              <span>{downloading ? 'Сборка ZIP...' : 'Скачать govee_local_ble.zip'}</span>
            </button>
          </div>

          <nav className="mt-6 flex gap-6 border-t border-white/[0.06] pt-3">
            <button
              type="button"
              onClick={() => setActiveTab('guide')}
              className={`inline-flex items-center gap-2 border-b-2 pb-2 text-sm font-medium transition-colors cursor-pointer ${
                activeTab === 'guide'
                  ? 'border-amber-400 text-white'
                  : 'border-transparent text-[#8E96A4] hover:text-[#D6DBE3]'
              }`}
            >
              <BookOpen className="h-4 w-4" />
              Установка и настройка
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('files')}
              className={`inline-flex items-center gap-2 border-b-2 pb-2 text-sm font-medium transition-colors cursor-pointer ${
                activeTab === 'files'
                  ? 'border-amber-400 text-white'
                  : 'border-transparent text-[#8E96A4] hover:text-[#D6DBE3]'
              }`}
            >
              <FileCode2 className="h-4 w-4" />
              Файлы интеграции
              <span className="font-mono text-xs text-[#6E7685]">
                {INTEGRATION_FILES.length}
              </span>
            </button>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-5 py-8 sm:px-8">
        {activeTab === 'guide' ? (
          <div className="space-y-8">
            <section className="grid gap-4 border-b border-white/[0.08] pb-8 sm:grid-cols-3">
              <div>
                <h2 className="font-display text-sm font-semibold text-white">
                  Проверенные модели
                </h2>
                <p className="mt-1.5 text-sm leading-relaxed text-[#9AA3B2]">
                  <span className="font-mono text-xs text-[#D6DBE3]">H6022</span> — Govee Table Lamp 2 (96 сцен), <span className="font-mono text-xs text-[#D6DBE3]">R1630</span> — Govee Lantern Floor Lamp S и <span className="font-mono text-xs text-[#D6DBE3]">H1630</span> — Govee Lantern Floor Lamp (107 сцен).
                </p>
              </div>
              <div>
                <h2 className="font-display text-sm font-semibold text-white">
                  Без встроенных сцен
                </h2>
                <p className="mt-1.5 text-sm leading-relaxed text-[#9AA3B2]">
                  Сцены автоматически скачиваются с <span className="font-mono text-xs text-[#D6DBE3]">app2.govee.com</span> без логина и ключа API, переводятся на русский и кэшируются локально.
                </p>
              </div>
              <div>
                <h2 className="font-display text-sm font-semibold text-white">
                  Двусторонняя связь
                </h2>
                <p className="mt-1.5 text-sm leading-relaxed text-[#9AA3B2]">
                  Фоновый опрос питания и яркости каждые 2 минуты (<span className="font-mono text-xs text-[#D6DBE3]">notify ...2b10</span>), иконки сущностей и локальный брендинг.
                </p>
              </div>
            </section>

            <section className="space-y-4">
              <div className="flex items-center gap-2">
                <FolderGit2 className="h-4 w-4 text-amber-400" />
                <h2 className="font-display text-lg font-semibold text-white">
                  1. Установка через Маркетплейс (HA 2026.11+) и автообновления
                </h2>
              </div>
              <ol className="space-y-2.5 text-sm leading-relaxed text-[#C4CBD6]">
                <li>
                  <span className="mr-2 font-mono text-xs text-amber-400">01</span>
                  Опубликуйте этот репозиторий на GitHub — в корне уже лежат <span className="font-mono text-xs text-white">hacs.json</span>, <span className="font-mono text-xs text-white">README.md</span>, <span className="font-mono text-xs text-white">custom_components/govee_local_ble/</span> и workflow проверки и авторелизов.
                </li>
                <li>
                  <span className="mr-2 font-mono text-xs text-amber-400">02</span>
                  В Home Assistant откройте <strong className="font-medium text-white">Настройки → Маркетплейс → ⋮ → Пользовательские репозитории</strong> (в старых версиях: <strong className="font-medium text-white">HACS → Интеграции</strong>), вставьте URL GitHub-репозитория, выберите категорию <strong className="font-medium text-white">Интеграция</strong> и нажмите <strong className="font-medium text-white">Добавить</strong>.
                </li>
                <li>
                  <span className="mr-2 font-mono text-xs text-amber-400">03</span>
                  Найдите <strong className="font-medium text-white">Govee Local BLE</strong>, нажмите <strong className="font-medium text-white">Установить</strong> и полностью перезапустите Home Assistant.
                </li>
                <li>
                  <span className="mr-2 font-mono text-xs text-amber-400">04</span>
                  Версия берётся напрямую из <span className="font-mono text-xs text-white">manifest.json</span>: workflow <span className="font-mono text-xs text-white">.github/workflows/release.yml</span> не меняет файлы и не делает коммитов, а только создаёт GitHub Release <span className="font-mono text-xs text-white">v&lt;version&gt;</span> (если такого релиза ещё нет), чтобы Маркетплейс увидел обновление. В GitHub включите <strong className="font-medium text-white">Settings → Actions → General → Workflow permissions → Read and write permissions</strong>.
                </li>
              </ol>
              <p className="text-xs text-[#7D8594]">
                Ручная установка: скачайте архив кнопкой выше, распакуйте папку <span className="font-mono">custom_components/govee_local_ble</span> в <span className="font-mono">/config/custom_components/</span> и перезапустите Home Assistant.
              </p>
            </section>

            <section className="space-y-3 border-t border-white/[0.08] pt-8">
              <h2 className="font-display text-lg font-semibold text-white">
                2. Конфиг ESP32 (ESPHome)
              </h2>
              <p className="text-sm text-[#9AA3B2]">
                На плате ESP32-C5 ничего специально для Govee добавлять или перепрошивать не нужно — достаточно универсального Bluetooth Proxy:
              </p>
              <CodeBlock code={ESPHOME_SNIPPET} language="yaml" />
            </section>

            <section className="space-y-3 border-t border-white/[0.08] pt-8">
              <h2 className="font-display text-lg font-semibold text-white">
                3. Добавление ламп в Home Assistant
              </h2>
              <ol className="space-y-2 text-sm leading-relaxed text-[#C4CBD6]">
                <li>
                  Перейдите в <strong className="font-medium text-white">Настройки → Устройства и службы</strong>. Найденные лампы <span className="font-mono text-xs text-white">H6022</span> и <span className="font-mono text-xs text-white">R1630</span> появятся автоматически.
                </li>
                <li>
                  Нажмите <strong className="font-medium text-white">Настроить</strong> (или добавьте вручную через <strong className="font-medium text-white">Добавить интеграцию → Govee Local BLE</strong>).
                </li>
                <li>
                  Оставьте формат RGB <span className="font-mono text-xs text-white">RGBIC (0x0D)</span>, шкалу яркости <span className="font-mono text-xs text-white">0–100%</span> и включённый опрос статуса. При первом запуске интеграция сама скачает и закэширует <span className="font-mono text-xs text-white">scenes_&lt;SKU&gt;.json</span> на русском языке.
                </li>
              </ol>
            </section>

            <section className="space-y-3 border-t border-white/[0.08] pt-8">
              <div className="flex items-center gap-2">
                <RefreshCw className="h-4 w-4 text-amber-400" />
                <h2 className="font-display text-lg font-semibold text-white">
                  4. Сервисы обновления сцен
                </h2>
              </div>
              <p className="text-sm text-[#9AA3B2]">
                Чтобы скачать свежие сцены вручную или обновить локальный кэш без перезапуска Home Assistant (<strong className="font-medium text-white">Инструменты разработчика → Действия</strong>):
              </p>
              <CodeBlock code={FETCH_SCENES_SNIPPET} language="yaml" />
              <p className="text-xs text-[#8E96A4]">
                После ручного редактирования файлов <span className="font-mono">scenes_*.json</span> вызовите действие <span className="font-mono text-[#D6DBE3]">govee_local_ble.reload_scenes</span>.
              </p>
            </section>

            <section className="space-y-3 border-t border-white/[0.08] pt-8">
              <div className="flex items-center gap-2">
                <LayoutGrid className="h-4 w-4 text-amber-400" />
                <h2 className="font-display text-lg font-semibold text-white">
                  5. Настройка карточек Lovelace
                </h2>
              </div>
              <p className="text-sm text-[#9AA3B2]">
                Готовые YAML-карточки лежат в папке <span className="font-mono text-xs text-white">dashboards/</span>: <span className="font-mono text-xs text-[#D6DBE3]">floor_lamp_r1630.yaml</span> (<span className="font-mono text-xs text-[#D6DBE3]">R1630</span>, 107 сцен, хэши <span className="font-mono text-xs text-[#D6DBE3]">#gfl-*</span>) и <span className="font-mono text-xs text-[#D6DBE3]">table_lamp_h6022.yaml</span> (<span className="font-mono text-xs text-[#D6DBE3]">H6022</span>, 96 сцен, хэши <span className="font-mono text-xs text-[#D6DBE3]">#sp-*</span>). Сводка префиксов эффектов — в <span className="font-mono text-xs text-[#D6DBE3]">effects_config.yaml</span>.
              </p>
              <ol className="space-y-2 text-sm leading-relaxed text-[#C4CBD6]">
                <li>
                  Установите из Маркетплейса / HACS карточки <strong className="font-medium text-white">Mushroom</strong> (<span className="font-mono text-xs text-white">mushroom-chips-card</span>), <strong className="font-medium text-white">Bubble Card</strong> (<span className="font-mono text-xs text-white">bubble-card</span>) и <strong className="font-medium text-white">Button Card</strong> (<span className="font-mono text-xs text-white">button-card</span>).
                </li>
                <li>
                  Откройте дашборд → <strong className="font-medium text-white">Редактировать → Добавить карточку → Вручную</strong>, вставьте YAML целиком и при необходимости замените <span className="font-mono text-xs text-white">entity_id</span>.
                </li>
                <li>
                  У каждой лампы свои уникальные хэши pop-up, а параметр <span className="font-mono text-xs text-white">button_type: name</span> убран из <span className="font-mono text-xs text-white">pop-up</span>, чтобы избежать ошибок валидации.
                </li>
              </ol>
            </section>

            <section className="space-y-3 border-t border-white/[0.08] pt-8">
              <div className="flex items-center gap-2">
                <Mic className="h-4 w-4 text-amber-400" />
                <h2 className="font-display text-lg font-semibold text-white">
                  6. Интеграция с Яндекс (Алиса)
                </h2>
              </div>
              <p className="text-sm text-[#9AA3B2]">
                В <span className="font-mono text-xs text-white">yandex_smart_home</span> указывайте точные <strong className="font-medium text-white">русские</strong> названия из <span className="font-mono text-xs text-[#D6DBE3]">effect_list</span> в формате списка <span className="font-mono text-xs text-[#D6DBE3]">["..."]</span>:
              </p>
              <CodeBlock code={YANDEX_SNIPPET} language="yaml" />
              <p className="text-xs leading-relaxed text-[#8E96A4]">
                После правки <span className="font-mono">configuration.yaml</span> перезапустите Home Assistant и в «Доме с Алисой» нажмите <strong className="font-medium text-[#D6DBE3]">«Обновить список устройств»</strong> внутри настроек навыка. Протокол Яндекса поддерживает только 18 стандартных сцен; остальные эффекты запускаются через отдельные скрипты HA.
              </p>
            </section>

            <section className="space-y-3 border-t border-white/[0.08] pt-8">
              <div className="flex items-center gap-2">
                <Terminal className="h-4 w-4 text-amber-400" />
                <h2 className="font-display text-lg font-semibold text-white">
                  7. Диагностика через SSH
                </h2>
              </div>
              <CodeBlock code={SSH_CHECK_SNIPPET} language="bash" />
            </section>
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-[290px_1fr]">
            <aside className="space-y-5">
              <div>
                <h2 className="mb-2 px-2 font-mono text-[11px] uppercase tracking-wider text-[#7D8594]">
                  custom_components/govee_local_ble
                </h2>
                <div className="space-y-0.5">
                  {integrationGroup.map((file) => {
                    const shortName = file.path.replace('custom_components/govee_local_ble/', '');
                    const isSelected = file.path === selectedFile.path;
                    return (
                      <button
                        key={file.path}
                        type="button"
                        onClick={() => setSelectedPath(file.path)}
                        className={`flex w-full items-center justify-between rounded-md px-2.5 py-2 text-left font-mono text-xs transition-colors cursor-pointer ${
                          isSelected
                            ? 'bg-amber-500/12 text-amber-300'
                            : 'text-[#B5BDCB] hover:bg-white/[0.04] hover:text-white'
                        }`}
                      >
                        <span className="truncate">{shortName}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="border-t border-white/[0.08] pt-4">
                <h2 className="mb-2 px-2 font-mono text-[11px] uppercase tracking-wider text-[#7D8594]">
                  GitHub / Marketplace
                </h2>
                <div className="space-y-0.5">
                  {repositoryGroup.map((file) => {
                    const isSelected = file.path === selectedFile.path;
                    return (
                      <button
                        key={file.path}
                        type="button"
                        onClick={() => setSelectedPath(file.path)}
                        className={`flex w-full items-center rounded-md px-2.5 py-2 text-left font-mono text-xs transition-colors cursor-pointer ${
                          isSelected
                            ? 'bg-amber-500/12 text-amber-300'
                            : 'text-[#B5BDCB] hover:bg-white/[0.04] hover:text-white'
                        }`}
                      >
                        <span className="truncate">{file.path}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="border-t border-white/[0.08] pt-4 px-2">
                <p className="text-xs leading-relaxed text-[#7D8594]">
                  В папке <span className="font-mono text-[#B5BDCB]">brand/</span> лежат готовые PNG-иконки: <span className="font-mono">icon.png</span>, <span className="font-mono">dark_icon.png</span> (256px) и <span className="font-mono">@2x</span> (512px). Файлы сцен в поставку не входят.
                </p>
              </div>
            </aside>

            <section className="min-w-0 overflow-hidden rounded-lg border border-white/[0.08] bg-[#0A0C10]">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.06] bg-white/[0.02] px-4 py-2.5">
                <span className="truncate font-mono text-xs text-[#E3E7EE]">
                  {selectedFile.path}
                </span>
                <CopyButton text={selectedFile.content} />
              </div>
              <pre className="max-h-[68vh] overflow-auto p-4 font-mono text-[12.5px] leading-relaxed text-[#D6DBE3]">
                <code>{selectedFile.content}</code>
              </pre>
            </section>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
