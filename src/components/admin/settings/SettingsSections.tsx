/** 普通链接触发各分区的 beforeunload 草稿保护。 */
export const SETTINGS_SECTIONS = [
  { id: 'about', label: '关于我们', href: '/admin/settings' },
  { id: 'org', label: '组织信息', href: '/admin/settings?section=org' },
  { id: 'analytics', label: '统计时区', href: '/admin/settings?section=analytics' },
] as const;
export type SettingsSection = (typeof SETTINGS_SECTIONS)[number]['id'];
export const sectionFrom = (v: string | string[] | undefined): SettingsSection =>
  v === 'org' ? 'org' : v === 'analytics' ? 'analytics' : 'about';

export default function SettingsSections({ current }: { current: SettingsSection }) {
  return (
    <nav className="st-sections" aria-label="站点设置分区">
      {SETTINGS_SECTIONS.map((s) => (
        <a key={s.id} href={s.href} aria-current={s.id === current ? 'page' : undefined}>{s.label}</a>
      ))}
    </nav>
  );
}
