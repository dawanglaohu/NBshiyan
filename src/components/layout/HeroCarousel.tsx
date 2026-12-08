'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { BRAND_MEDIA } from '@/lib/home/brandMedia';
import './HeroCarousel.css';

const CITY_DWELL_MS = 7000;
const VIDEO_START_TIMEOUT_MS = 15000;
type Phase = 'city' | 'starting' | 'playing' | 'ended' | 'unavailable';

function AnimatedMedia() {
  const video = useRef<HTMLVideoElement>(null);
  const [phase, setPhase] = useState<Phase>('city');
  const [gif, setGif] = useState<'loading' | 'ready' | 'failed'>('loading');

  useEffect(() => {
    if (gif === 'loading' || (phase !== 'city' && phase !== 'ended')) return;
    const timer = window.setTimeout(() => setPhase('starting'), CITY_DWELL_MS);
    return () => window.clearTimeout(timer);
  }, [gif, phase]);

  useEffect(() => {
    if (phase !== 'starting' || !video.current) return;
    let current = true;
    const unavailable = () => { if (current) setPhase('unavailable'); };
    const timer = window.setTimeout(unavailable, VIDEO_START_TIMEOUT_MS);
    // play() also restarts an ended video at the beginning of the next cycle.
    video.current.play().catch(unavailable);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [phase]);

  return <>
    {gif !== 'failed' && (
      // Render the approved animated GIF directly above its same-size poster.
      // eslint-disable-next-line @next/next/no-img-element
      <img className="hero-city-motion" src={BRAND_MEDIA.scene.gif} width={1384} height={720} alt=""
        onLoad={() => setGif('ready')} onError={() => setGif('failed')} />
    )}
    {gif !== 'loading' && phase !== 'unavailable' && (
      <video ref={video} className="hero-film" data-visible={phase === 'playing'}
        autoPlay={phase === 'starting' || phase === 'playing'} preload="auto" muted playsInline disablePictureInPicture disableRemotePlayback
        poster={BRAND_MEDIA.video.poster} onPlaying={() => setPhase('playing')} onEnded={() => setPhase('ended')}
        onError={event => {
          if (event.target === event.currentTarget || !(event.target as Element).nextElementSibling) setPhase('unavailable');
        }}>
        <source media="(max-width: 767px)" src={BRAND_MEDIA.video.compact} type="video/mp4" />
        <source src={BRAND_MEDIA.video.full} type="video/mp4" />
      </video>
    )}
  </>;
}

export default function HeroCarousel({ children }: { children: ReactNode }) {
  const region = useRef<HTMLElement>(null);
  const [animate, setAnimate] = useState(false);

  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const connection = (navigator as Navigator & { connection?: EventTarget & { saveData: boolean } }).connection;
    let inView = false;
    const update = () => setAnimate(inView && !document.hidden && !motion.matches && !connection?.saveData);
    const observer = new IntersectionObserver(([entry]) => {
      inView = entry.isIntersecting;
      update();
    });
    observer.observe(region.current!);
    motion.addEventListener('change', update);
    connection?.addEventListener('change', update);
    document.addEventListener('visibilitychange', update);
    return () => {
      observer.disconnect();
      motion.removeEventListener('change', update);
      connection?.removeEventListener('change', update);
      document.removeEventListener('visibilitychange', update);
    };
  }, []);

  return (
    <section ref={region} className="hero hero-carousel" aria-labelledby="home-headline">
      <div className="hero-backdrop" aria-hidden="true">
        {/* Both responsive WebP posters show the GIF's first frame. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={BRAND_MEDIA.scene.pauseStill}
          srcSet={BRAND_MEDIA.scene.pauseStill + ' 1384w, ' + BRAND_MEDIA.scene.largeStill + ' 2000w'}
          sizes="100vw" fetchPriority="high" width={1384} height={720} alt="" />
        {animate && <AnimatedMedia />}
      </div>
      <div className="container hero-copy">{children}</div>
    </section>
  );
}
