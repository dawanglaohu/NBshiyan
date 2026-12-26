import type { Metadata } from 'next';
import { connection } from 'next/server';
import { getServerConfig } from '@/lib/server/config';
import { pageMetadata } from '@/lib/seo/pageMeta';
import { getTranslations, setRequestLocale } from 'next-intl/server';
import InquiryWizard from '@/components/inquiry/InquiryWizard';
import ContactChatEntry from '@/components/chat/ContactChatEntry';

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
  return (
    <main className="container contact-surface">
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
    </main>
  );
}
