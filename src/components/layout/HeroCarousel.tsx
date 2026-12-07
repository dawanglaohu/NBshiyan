'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { BRAND_MEDIA } from '@/lib/home/brandMedia';
import Image from 'next/image';
import './HeroCarousel.css';

const ROTATION_MS = 7000;

type Labels = {
  previous: string; next: string; pause: string; resume: string;
  city: string; production: string; watch: string; close: string;
};

function ProductionSources() {
  return <>
    <source media="(max-width: 767px)" src={BRAND_MEDIA.video.compact} type="video/mp4" />
    <source src={BRAND_MEDIA.video.full} type="video/mp4" />
  </>;
}

function ProductionSlide({ active, animate }: { active: boolean; animate: boolean }) {
  const video = useRef<HTMLVideoElement>(null);
  const [visited, setVisited] = useState(false);
  const [started, setStarted] = useState(false);
  const [failed, setFailed] = useState(false);
  const playing = active && animate;
  useEffect(() => {
    if (active) setVisited(true);
  }, [active]);

  useEffect(() => {
    const player = video.current;
    if (!player) return;
    if (!playing) {
      player.pause();
      return;
    }
    let current = true;
    player.play().catch(() => { if (current) setFailed(true); });
    return () => { current = false; };
  }, [playing]);

  return (
    <div className="hero-slide" data-active={active}>
      {(active || visited) && <Image unoptimized fill src={BRAND_MEDIA.video.poster} alt="" />}
      {!failed && (playing || started) && (
        <video ref={video} autoPlay muted loop playsInline preload="none" poster={BRAND_MEDIA.video.poster}
          onPlaying={() => setStarted(true)}
          onError={event => {
            const source = event.target as Element;
            if (source === event.currentTarget || !source.nextElementSibling) setFailed(true);
          }}>
          <ProductionSources />
        </video>
      )}
    </div>
  );
}

export default function HeroCarousel({ labels, children }: { labels: Labels; children: ReactNode }) {
  const region = useRef<HTMLElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const [slide, setSlide] = useState(0);
  const [paused, setPaused] = useState(true);
  const [hovered, setHovered] = useState(false);
  const [keyboardFocus, setKeyboardFocus] = useState(false);
  const [inView, setInView] = useState(false);
  const [pageVisible, setPageVisible] = useState(false);
  const [watching, setWatching] = useState(false);
  const [gifFailed, setGifFailed] = useState(false);

  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const connection = (navigator as Navigator & { connection?: { saveData: boolean } }).connection;
    const updateMotion = () => setPaused(motion.matches || connection?.saveData === true);
    const updateVisibility = () => setPageVisible(document.visibilityState === 'visible');
    updateMotion();
    updateVisibility();
    motion.addEventListener('change', updateMotion);
    document.addEventListener('visibilitychange', updateVisibility);
    const observer = new IntersectionObserver(([entry]) => setInView(entry.isIntersecting));
    observer.observe(region.current!);
    return () => {
      motion.removeEventListener('change', updateMotion);
      document.removeEventListener('visibilitychange', updateVisibility);
      observer.disconnect();
    };
  }, []);

  const animate = !paused && inView && pageVisible && !watching;
  useEffect(() => {
    if (!animate || hovered || keyboardFocus) return;
    const timer = window.setTimeout(() => setSlide(current => 1 - current), ROTATION_MS);
    return () => window.clearTimeout(timer);
  }, [slide, animate, hovered, keyboardFocus]);

  const step = () => setSlide(current => 1 - current);
  return (
    <section ref={region} className="hero hero-carousel" aria-labelledby="home-headline"
      onPointerEnter={event => setHovered(event.pointerType === 'mouse')}
      onPointerLeave={() => setHovered(false)}
      onFocusCapture={event => setKeyboardFocus(event.target.matches(':focus-visible'))}
      onBlurCapture={event => { if (!event.currentTarget.contains(event.relatedTarget)) setKeyboardFocus(false); }}>
      <div className="hero-backdrop" aria-hidden="true">
        <div className="hero-slide" data-active={slide === 0}>
          {/* The two pre-encoded WebP sizes share the GIF’s first frame. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={BRAND_MEDIA.scene.pauseStill}
            srcSet={BRAND_MEDIA.scene.pauseStill + ' 1384w, ' + BRAND_MEDIA.scene.largeStill + ' 2000w'}
            sizes="100vw" fetchPriority="high" width={1384} height={720} alt="" />
          {slide === 0 && animate && !gifFailed && <Image unoptimized fill loading="eager" src={BRAND_MEDIA.scene.gif} alt="" onError={() => setGifFailed(true)} />}
        </div>
        <ProductionSlide active={slide === 1} animate={animate} />
      </div>
      <div className="container hero-copy">{children}</div>
      <div className="hero-pagination">
        <button type="button" aria-label={labels.previous} onClick={step}><span className="hero-chevron previous" /></button>
        {[labels.city, labels.production].map((label, index) => (
          <button type="button" className="hero-dot" key={label} aria-label={label}
            aria-current={slide === index ? 'true' : undefined} onClick={() => setSlide(index)} />
        ))}
        <button type="button" aria-label={labels.next} onClick={step}><span className="hero-chevron" /></button>
        <button type="button" aria-label={paused ? labels.resume : labels.pause} className="hero-toggle"
          onClick={() => setPaused(value => !value)}><span className={paused ? 'hero-play' : 'hero-pause'} /></button>
      </div>
      {slide === 1 && (
        <button type="button" className="hero-watch" aria-haspopup="dialog" onClick={() => {
          dialog.current?.showModal();
          setWatching(true);
        }}><span className="hero-play" />{labels.watch}</button>
      )}
      <dialog className="hero-dialog" ref={dialog} aria-label={labels.production} onClose={() => setWatching(false)}>
        <button type="button" className="hero-close" onClick={() => dialog.current?.close()}>{labels.close}</button>
        {watching && <video controls autoPlay playsInline poster={BRAND_MEDIA.video.poster}><ProductionSources /></video>}
      </dialog>
    </section>
  );
}
