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

export default async function ContactPage({ params, searchParams }: {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ product?: string; from?: string; email?: string }>;
}) {
  const { locale } = await params;
  setRequestLocale(locale);
  await connection();
  const { chatAvailable } = getServerConfig();
  const { product, from, email } = await searchParams;
  const fromQuote = from === 'quote';
  const t = await getTranslations('Contact');
  return (
    <main className="container contact-surface">
      <div className="contact-body">
        <h1>{t('title')}</h1>
        {chatAvailable && <p className="contact-intro">{t('intro')}</p>}
        <ContactChatEntry available={chatAvailable} fromQuote={fromQuote}
          product={typeof product === 'string' ? product : undefined} />
        <details className="contact-form" id="contact-email" open={!chatAvailable || email === '1'}>
          <summary data-testid="contact-email-toggle">{t('emailForm')}</summary>
          <InquiryWizard />
        </details>
      </div>
    </main>
  );
}
