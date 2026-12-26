// 3.11.3 的 D1 只测 Tailwind 间距类。桌面端仅在探针同时提供两项依据时接受不适用。
export function desktopD1(verdict?: Record<string, unknown>) {
  return verdict?.tailwindDetected === false && verdict.d1Reason === 'non-tailwind-na' ? 'n/a' : 'pass';
}
