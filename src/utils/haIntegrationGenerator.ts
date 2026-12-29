import JSZip from 'jszip';

import manifestJson from '../../custom_components/govee_local_ble/manifest.json?raw';
import constPy from '../../custom_components/govee_local_ble/const.py?raw';
import blePy from '../../custom_components/govee_local_ble/ble.py?raw';
import cryptoPy from '../../custom_components/govee_local_ble/crypto.py?raw';
import sceneFetcherPy from '../../custom_components/govee_local_ble/scene_fetcher.py?raw';
import initPy from '../../custom_components/govee_local_ble/__init__.py?raw';
import configFlowPy from '../../custom_components/govee_local_ble/config_flow.py?raw';
import lightPy from '../../custom_components/govee_local_ble/light.py?raw';
import servicesYaml from '../../custom_components/govee_local_ble/services.yaml?raw';
import ruJson from '../../custom_components/govee_local_ble/translations/ru.json?raw';
import enJson from '../../custom_components/govee_local_ble/translations/en.json?raw';

import hacsJson from '../../hacs.json?raw';
import readmeMd from '../../README.md?raw';
import validateYml from '../../.github/workflows/validate.yml?raw';
import releaseYml from '../../.github/workflows/release.yml?raw';

import iconPngUrl from '../../custom_components/govee_local_ble/brand/icon.png';
import icon2xPngUrl from '../../custom_components/govee_local_ble/brand/icon@2x.png';

export const GOVEE_BLE_ICON_URL = iconPngUrl;

export interface IntegrationFileEntry {
  path: string;
  content: string;
  group: 'integration' | 'repository';
}

export const INTEGRATION_FILES: IntegrationFileEntry[] = [
  {path: 'custom_components/govee_local_ble/manifest.json', content: manifestJson, group: 'integration'},
  {path: 'custom_components/govee_local_ble/__init__.py', content: initPy, group: 'integration'},
  {path: 'custom_components/govee_local_ble/const.py', content: constPy, group: 'integration'},
  {path: 'custom_components/govee_local_ble/ble.py', content: blePy, group: 'integration'},
  {path: 'custom_components/govee_local_ble/crypto.py', content: cryptoPy, group: 'integration'},
  {path: 'custom_components/govee_local_ble/scene_fetcher.py', content: sceneFetcherPy, group: 'integration'},
  {path: 'custom_components/govee_local_ble/config_flow.py', content: configFlowPy, group: 'integration'},
  {path: 'custom_components/govee_local_ble/light.py', content: lightPy, group: 'integration'},
  {path: 'custom_components/govee_local_ble/services.yaml', content: servicesYaml, group: 'integration'},
  {path: 'custom_components/govee_local_ble/translations/ru.json', content: ruJson, group: 'integration'},
  {path: 'custom_components/govee_local_ble/translations/en.json', content: enJson, group: 'integration'},
  {path: 'hacs.json', content: hacsJson, group: 'repository'},
  {path: 'README.md', content: readmeMd, group: 'repository'},
  {path: '.github/workflows/validate.yml', content: validateYml, group: 'repository'},
  {path: '.github/workflows/release.yml', content: releaseYml, group: 'repository'},
];

export const INTEGRATION_VERSION = (() => {
  try {
    return (JSON.parse(manifestJson) as {version?: string}).version || '1.0.0.0';
  } catch {
    return '1.0.0.0';
  }
})();

async function fetchBinary(url: string): Promise<ArrayBuffer | null> {
  try {
    const res = await fetch(url);
    if (!res.ok) return null;
    return await res.arrayBuffer();
  } catch {
    return null;
  }
}

export async function downloadHaIntegrationZip(): Promise<string> {
  const zip = new JSZip();
  for (const file of INTEGRATION_FILES) {
    if (file.group === 'integration') {
      zip.file(file.path, file.content);
    }
  }
  const [icon256, icon512] = await Promise.all([
    fetchBinary(iconPngUrl),
    fetchBinary(icon2xPngUrl),
  ]);
  if (icon256) {
    zip.file('custom_components/govee_local_ble/brand/icon.png', icon256);
    zip.file('custom_components/govee_local_ble/brand/dark_icon.png', icon256);
  }
  if (icon512) {
    zip.file('custom_components/govee_local_ble/brand/icon@2x.png', icon512);
    zip.file('custom_components/govee_local_ble/brand/dark_icon@2x.png', icon512);
  }
  const blob = await zip.generateAsync({type: 'blob'});
  const filename = 'govee_local_ble.zip';
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  return filename;
}
