import type { Metadata } from 'next';
import { connection } from 'next/server';
import { getServerConfig } from '@/lib/server/config';
import { pageMetadata } from '@/lib/seo/pageMeta';
import { getTranslations, setRequestLocale } from 'next-intl/server';
import InquiryWizard from '@/components/inquiry/InquiryWizard';
import { readPublicContactChannels } from '@/components/inquiry/contact-channels';
import ContactChatEntry from '@/components/chat/ContactChatEntry';
import './contact-sidebar.css';

const CAPABILITY_KEYS = ['ownFactory', 'supplyChain', 'customization', 'sampling', 'quality'] as const;
const PROCESS_STEPS = ['1', '2', '3', '4', '5'] as const;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: 'Contact' });
  return pageMetadata({ locale, path: '/contact', title: t('metaTitle'), description: t('metaDescription'), ogSlug: 'contact', ogAlt: t('ogImageAlt') });
}

export default async function ContactPage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  await connection();
  const { chatAvailable } = getServerConfig();
  const t = await getTranslations('Contact');
  const company = await getTranslations('Company');
  const factory = await getTranslations('Factory');
  const channels = readPublicContactChannels();

  const channelLabel = (kind: 'email' | 'whatsapp' | 'telegram') => {
    if (kind === 'email') return t('sidebar.emailLabel');
    if (kind === 'whatsapp') return t('sidebar.whatsappLabel');
    return t('sidebar.telegramLabel');
  };

  return (
    <main className="container contact-surface">
      <div className="contact-layout">
        <div className="contact-body">
          <div className="contact-heading">
            <h1>{t('title')}</h1>
            <ContactChatEntry available={chatAvailable} />
          </div>
          <p className="contact-intro">{t('intro')}</p>
          <div className="contact-form" id="contact-email">
            <InquiryWizard />
          </div>
        </div>

        <aside className="contact-sidebar" aria-label={t('sidebar.label')} data-testid="contact-trust-sidebar">
          {channels.length > 0 && (
            <section className="contact-side-card" data-testid="contact-direct-channels">
              <h2>{t('sidebar.directTitle')}</h2>
              <p className="contact-side-hint">{t('sidebar.directHint')}</p>
              <ul className="contact-channel-list">
                {channels.map((ch) => (
                  <li key={ch.kind}>
                    <a
                      className="contact-channel-link"
                      href={ch.href}
                      target={ch.kind === 'email' ? undefined : '_blank'}
                      rel={ch.kind === 'email' ? undefined : 'noopener noreferrer'}
                      data-testid={`contact-channel-${ch.kind}`}
                    >
                      <span className="contact-channel-kind">{channelLabel(ch.kind)}</span>
                      <span className="contact-channel-value">{ch.display}</span>
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="contact-side-card" data-testid="contact-capabilities">
            <h2>{t('sidebar.capabilitiesTitle')}</h2>
            <ul className="contact-claim-list">
              {CAPABILITY_KEYS.map((key) => (
                <li key={key}>{company(`claims.${key}`)}</li>
              ))}
            </ul>
          </section>

          <section className="contact-side-card" data-testid="contact-process">
            <h2>{t('sidebar.processTitle')}</h2>
            <ol className="contact-step-list">
              {PROCESS_STEPS.map((num) => (
                <li key={num}>
                  <span className="contact-step-num" aria-hidden="true">{num}</span>
                  <div>
                    <span className="contact-step-title">{factory(`steps.${num}.title`)}</span>
                    <span className="contact-step-desc">{factory(`steps.${num}.desc`)}</span>
                  </div>
                </li>
              ))}
            </ol>
          </section>
        </aside>
      </div>
    </main>
  );
}
