function readMeta(name: string): string {
  if (typeof document === 'undefined') return '';
  return (document.querySelector(`meta[name="${name}"]`)?.getAttribute('content') || '').trim();
}

function resolveOrigin(setting: string): string {
  if (!setting || setting === 'same-origin') {
    if (typeof window === 'undefined') return '';
    if (window.location.hostname.endsWith('.github.io')) return '';
    return window.location.origin;
  }
  return setting.replace(/\/+$/, '');
}

export function getApiBase(): string {
  const envBase = (import.meta.env?.VITE_API_BASE as string | undefined)?.trim();
  if (envBase) return resolveOrigin(envBase);
  return resolveOrigin(readMeta('tloomberg-api-base') || 'same-origin');
}

export function getAuthApiBase(): string {
  const envBase = (import.meta.env?.VITE_AUTH_API_BASE as string | undefined)?.trim();
  if (envBase) return resolveOrigin(envBase);
  return resolveOrigin(readMeta('tloomberg-auth-api') || 'same-origin');
}
