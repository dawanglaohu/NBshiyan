'use client';

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { BRAND_MEDIA } from '@/lib/home/brandMedia';
import './HeroCarousel.css';

const CITY_DWELL_MS = 7000;
const POSTER_DWELL_MS = 8000;
type Phase = 'city' | 'starting' | 'playing' | 'poster';

function AnimatedMedia() {
  const cityImage = useRef<HTMLImageElement>(null);
  const player = useRef<HTMLVideoElement>(null);
  const [phase, setPhase] = useState<Phase>('city');
  const [gifFailed, setGifFailed] = useState(false);
  const [file, setFile] = useState<'compact' | 'full' | null>(null);

  const returnToCity = useCallback(() => {
    setGifFailed(false);
    setPhase('city');
  }, []);

  useEffect(() => {
    // A cached image can finish with an error before React attaches onError.
    const city = cityImage.current;
    if (city?.complete && !city.naturalWidth) setGifFailed(true);
    const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection;
    setFile(connection?.saveData || matchMedia('(max-width: 767px)').matches ? 'compact' : 'full');
  }, []);

  useEffect(() => {
    const video = player.current;
    if (!video) return;
    if (phase === 'starting') {
      let current = true;
      const fallback = () => { if (current) setPhase('poster'); };
      const deadline = window.setTimeout(fallback, POSTER_DWELL_MS);
      if (video.error) video.load();
      video.muted = true;
      if (video.readyState >= HTMLMediaElement.HAVE_METADATA) video.currentTime = 0;
      video.play().catch(fallback);
      return () => {
        current = false;
        window.clearTimeout(deadline);
      };
    }

    if (phase === 'playing') {
      // Let the whole film play, but leave a decoder that has stopped advancing.
      let deadline: number;
      const progress = () => {
        window.clearTimeout(deadline);
        deadline = window.setTimeout(returnToCity, POSTER_DWELL_MS);
      };
      progress();
      video.addEventListener('timeupdate', progress);
      return () => {
        window.clearTimeout(deadline);
        video.removeEventListener('timeupdate', progress);
      };
    }

    video.pause();
    const delay = phase === 'city' ? CITY_DWELL_MS : POSTER_DWELL_MS;
    const timer = window.setTimeout(phase === 'city' ? () => setPhase('starting') : returnToCity, delay);
    return () => window.clearTimeout(timer);
  }, [phase, returnToCity]);

  const showProduction = phase === 'playing' || phase === 'poster';
  return <>
    {!gifFailed && (
      // eslint-disable-next-line @next/next/no-img-element -- Serve the original animation directly.
      <img ref={cityImage} className="hero-city-motion" src={BRAND_MEDIA.scene.gif} fetchPriority="low" width={1384} height={720}
        alt="" onError={() => setGifFailed(true)} />
    )}
    <div className="hero-production" data-visible={showProduction}>
      {/* eslint-disable-next-line @next/next/no-img-element -- Keep a decoded production still underneath the player. */}
      <img src={BRAND_MEDIA.video.poster} alt="" fetchPriority="low" />
      <video ref={player} className="hero-film" data-visible={phase === 'playing'}
        src={file ? BRAND_MEDIA.video[file] : undefined} poster={BRAND_MEDIA.video.poster}
        autoPlay={phase === 'starting' || phase === 'playing'} preload="auto" muted playsInline
        disablePictureInPicture disableRemotePlayback
        onPlaying={event => {
          if (phase === 'starting' || phase === 'playing') setPhase('playing');
          else event.currentTarget.pause();
        }}
        onEnded={returnToCity}
        onError={() => { if (phase === 'starting' || phase === 'playing') setPhase('poster'); }} />
    </div>
  </>;
}

export default function HeroCarousel({ children }: { children: ReactNode }) {
  const region = useRef<HTMLElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const element = region.current!;
    const bounds = element.getBoundingClientRect();
    let inView = bounds.bottom > 0 && bounds.top < window.innerHeight;
    const update = () => setVisible(inView && !document.hidden);
    const observer = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(([entry]) => {
      inView = entry.isIntersecting;
      update();
    });
    if (observer) observer.observe(element);
    else inView = true;
    update();
    document.addEventListener('visibilitychange', update);
    return () => {
      observer?.disconnect();
      document.removeEventListener('visibilitychange', update);
    };
  }, []);

  return (
    <section ref={region} className="hero hero-carousel" aria-labelledby="home-headline">
      <div className="hero-backdrop" aria-hidden="true">
        {/* eslint-disable-next-line @next/next/no-img-element -- The responsive WebP is the GIF's first-frame fallback. */}
        <img src={BRAND_MEDIA.scene.pauseStill}
          srcSet={BRAND_MEDIA.scene.pauseStill + ' 1384w, ' + BRAND_MEDIA.scene.largeStill + ' 2000w'}
          sizes="100vw" fetchPriority="high" width={1384} height={720} alt="" />
        {visible && <AnimatedMedia />}
      </div>
      <div className="container hero-copy">{children}</div>
    </section>
  );
}
