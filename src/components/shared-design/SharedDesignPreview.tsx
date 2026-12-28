'use client';

import dynamic from 'next/dynamic';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { BoxView } from '@/components/three/FoldBox';
import type { CameraAction, SceneItem } from '@/components/three/GalleryScene';
import SceneErrorBoundary from '@/components/three/SceneErrorBoundary';
import { COARSE_QUERY, hintText } from '@/components/three/hint';
import { accessibilityCopy, TOUCH_TARGET_PX } from '@/lib/three/model-accessibility';
import { fallbackCopy, retryAllowed, type ModelFailureReason } from '@/lib/three/model-fallback';
import { detectWebGLSupport } from '@/lib/three/webgl-support';

const GalleryScene = dynamic(() => import('@/components/three/GalleryScene'), { ssr: false });

const VIEW_SLUGS = new Set(['gift-boxes', 'wine-boxes', 'corrugated-boxes']);
const FIT_ARC = new Set(['wine-boxes']);
const VIEWS: BoxView[] = ['closed', 'open', 'dieline'];
const TOUCH_TARGET_STYLE = { minWidth: TOUCH_TARGET_PX, minHeight: TOUCH_TARGET_PX } as const;

const COPY = {
  en: {
    drag: 'Drag to rotate 3D',
    tap: 'Tap to rotate 3D',
    done: 'Done',
    loading: 'Loading 3D preview…',
    viewsLabel: 'Packaging view',
    views: { closed: 'Closed', open: 'Open', dieline: 'Dieline' },
    copyLink: 'Copy share link',
    copied: 'Link copied',
    copyFailed: 'Copy failed',
  },
  ru: {
    drag: 'Потяните, чтобы повернуть 3D',
    tap: 'Нажмите, чтобы повернуть 3D',
    done: 'Готово',
    loading: 'Загрузка 3D-превью…',
    viewsLabel: 'Вид упаковки',
    views: { closed: 'Закрыта', open: 'Открыта', dieline: 'Развёртка' },
    copyLink: 'Скопировать ссылку',
    copied: 'Ссылка скопирована',
    copyFailed: 'Не удалось скопировать',
  },
} as const;

export type SharedDesignPreviewProps = {
  locale: 'en' | 'ru';
  slug: string;
  productName: string;
  modelUrl?: string;
  posterUrl: string;
  posterAlt: string;
  animated?: boolean;
  animationClips?: { open?: string; unfold?: string };
  premium?: boolean;
};

export function SharedDesignPreview({
  locale,
  slug,
  productName,
  modelUrl,
  posterUrl,
  posterAlt,
  animationClips,
  premium = false,
}: SharedDesignPreviewProps) {
  const c = COPY[locale];
  const a11y = accessibilityCopy(locale);
  const fallback = fallbackCopy(locale);

  const rootRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);

  const [webgl, setWebgl] = useState<'unknown' | 'ok' | 'unavailable'>('unknown');
  const [sceneDead, setSceneDead] = useState(false);
  const [contextLost, setContextLost] = useState(false);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const [failureReason, setFailureReason] = useState<ModelFailureReason>('LOAD_ERROR');
  const [attempt, setAttempt] = useState(0);
  const [active, setActive] = useState(false);
  const [coarse, setCoarse] = useState(false);
  const [fine, setFine] = useState(false);
  const [paused, setPaused] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [view, setView] = useState<BoxView>('closed');
  const [zoom, setZoom] = useState<{ id: number; delta: number }>({ id: 0, delta: 0 });
  const [command, setCommand] = useState<{ id: number; action?: CameraAction }>({ id: 0 });

  useEffect(() => {
    setWebgl(detectWebGLSupport() ? 'ok' : 'unavailable');
    const mqCoarse = window.matchMedia(COARSE_QUERY);
    const mqFine = window.matchMedia('(pointer: fine)');
    const mqReduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const sync = () => {
      setCoarse(mqCoarse.matches);
      setFine(mqFine.matches);
      setReducedMotion(mqReduced.matches);
    };
    sync();
    mqCoarse.addEventListener?.('change', sync);
    mqFine.addEventListener?.('change', sync);
    mqReduced.addEventListener?.('change', sync);
    return () => {
      mqCoarse.removeEventListener?.('change', sync);
      mqFine.removeEventListener?.('change', sync);
      mqReduced.removeEventListener?.('change', sync);
    };
  }, []);

  const sceneBlocked = !modelUrl || sceneDead || webgl === 'unavailable' || contextLost;
  const showFallbackBar = Boolean(modelUrl) && (sceneBlocked || failed);

  const onReady = useCallback(() => {
    setReady(true);
    setFailed(false);
  }, []);

  const onError = useCallback((_slug: string, reason: ModelFailureReason = 'LOAD_ERROR') => {
    setFailed(true);
    setFailureReason(reason);
  }, []);

  const onContextLost = useCallback(() => {
    setContextLost(true);
  }, []);

  const handleRetry = useCallback(() => {
    if (!retryAllowed(attempt)) return;
    setAttempt((n) => n + 1);
    setReady(false);
    setFailed(false);
    setSceneDead(false);
    setContextLost(false);
    if (webgl === 'unavailable') {
      setWebgl(detectWebGLSupport() ? 'ok' : 'unavailable');
    }
  }, [attempt, webgl]);

  const requestZoom = useCallback((delta: number) => {
    setZoom((prev) => ({ id: prev.id + 1, delta }));
  }, []);

  const requestCamera = useCallback((action: CameraAction) => {
    setCommand((prev) => ({ id: prev.id + 1, action }));
  }, []);

  const sceneItems = useMemo<SceneItem[]>(() => {
    if (!modelUrl || sceneBlocked || failed || webgl !== 'ok') return [];
    return [
      {
        slug,
        model: modelUrl,
        visible: true,
        active,
        directRotate: fine,
        spin: !paused && !reducedMotion && !active,
        zoomId: zoom.id,
        zoomDelta: zoom.delta,
        commandId: command.id,
        command: command.action,
        view,
        animationClips,
        fitArc: FIT_ARC.has(slug),
        dark: premium,
        attempt,
        track: trackRef,
      },
    ];
  }, [
    modelUrl,
    sceneBlocked,
    failed,
    webgl,
    slug,
    active,
    fine,
    paused,
    reducedMotion,
    zoom,
    command,
    view,
    animationClips,
    premium,
    attempt,
  ]);

  const reasonKey: ModelFailureReason =
    webgl === 'unavailable' || contextLost ? 'WEBGL_UNAVAILABLE' : failureReason;
  const canRetry = retryAllowed(attempt);
  const supportsViews = VIEW_SLUGS.has(slug);
  const hint = hintText(
    {
      failed: sceneBlocked || failed,
      started: Boolean(modelUrl) && webgl === 'ok',
      ready,
      interacting: active,
      coarse,
    },
    { tap: c.tap, drag: c.drag, loading: c.loading },
  );
  const fallbackMessage = !canRetry
    ? fallback.retryLimit
    : reasonKey === 'WEBGL_UNAVAILABLE'
      ? fallback.webgl
      : fallback.failed;

  return (
    <div ref={rootRef} className={`card${premium ? ' theme-premium' : ''}`}>
      <div
        className={`stage${active ? ' active' : ''}`}
        data-testid="shared-design-stage"
        onClick={() => {
          if (coarse && !active) setActive(true);
        }}
      >
        {/* 静态产品海报图：首屏立即可见；WebGL 不可用或模型加载失败时作为安全回退 */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={posterUrl}
          alt={posterAlt}
          style={{ opacity: ready && !sceneBlocked && !failed ? 0 : 1 }}
        />

        <div
          ref={trackRef}
          className="view"
          data-slug={slug}
          aria-label={productName}
          role="img"
        />

        {hint && (
          <span className="hint" role={ready ? undefined : 'status'}>
            {hint}
          </span>
        )}

        {active && coarse && (
          <button
            type="button"
            className="btn sm done"
            onClick={(e) => {
              e.stopPropagation();
              setActive(false);
            }}
          >
            {c.done}
          </button>
        )}

        {showFallbackBar && (
          <div
            role="status"
            style={{
              position: 'absolute',
              left: 8,
              right: 8,
              bottom: 8,
              display: 'flex',
              gap: 8,
              alignItems: 'center',
              justifyContent: 'space-between',
              background: '#ffffff',
              color: '#000000',
              border: '2px solid #000000',
              padding: '6px 10px',
              zIndex: 2,
            }}
          >
            <p style={{ margin: 0, fontSize: 13, lineHeight: '18px' }}>{fallbackMessage}</p>
            {canRetry && (
              <button
                type="button"
                className="btn sm ghost"
                style={TOUCH_TARGET_STYLE}
                onClick={handleRetry}
              >
                {fallback.retry}
              </button>
            )}
          </div>
        )}
      </div>

      {/* 3D 交互工具栏与视角切换 */}
      {Boolean(modelUrl) && !sceneBlocked && !failed && (
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 8,
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '12px 16px',
            borderTop: '1px solid var(--line)',
          }}
        >
          {supportsViews && (
            <div role="group" aria-label={c.viewsLabel} style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {VIEWS.map((v) => (
                <button
                  key={v}
                  type="button"
                  className="btn sm ghost"
                  aria-pressed={view === v}
                  style={{
                    ...TOUCH_TARGET_STYLE,
                    ...(view === v
                      ? { background: 'var(--accent)', borderColor: 'var(--accent)', color: 'var(--on-accent)' }
                      : {}),
                  }}
                  onClick={() => setView(v)}
                >
                  {c.views[v]}
                </button>
              ))}
            </div>
          )}

          <div
            role="toolbar"
            aria-label={`${a11y.controls}: ${productName}`}
            style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}
          >
            <button
              type="button"
              className="btn sm ghost"
              style={TOUCH_TARGET_STYLE}
              aria-label={a11y.rotateLeft}
              onClick={() => requestCamera({ kind: 'rotate', azimuth: 0.35 })}
            >
              ↺
            </button>
            <button
              type="button"
              className="btn sm ghost"
              style={TOUCH_TARGET_STYLE}
              aria-label={a11y.rotateRight}
              onClick={() => requestCamera({ kind: 'rotate', azimuth: -0.35 })}
            >
              ↻
            </button>
            <button
              type="button"
              className="btn sm ghost"
              style={TOUCH_TARGET_STYLE}
              aria-label={a11y.zoomIn}
              onClick={() => requestZoom(-120)}
            >
              +
            </button>
            <button
              type="button"
              className="btn sm ghost"
              style={TOUCH_TARGET_STYLE}
              aria-label={a11y.zoomOut}
              onClick={() => requestZoom(120)}
            >
              −
            </button>
            <button
              type="button"
              className="btn sm ghost"
              style={TOUCH_TARGET_STYLE}
              aria-pressed={paused}
              aria-label={paused ? a11y.resume : a11y.pause}
              onClick={() => setPaused((p) => !p)}
            >
              {paused ? '▶' : '⏸'}
            </button>
            <button
              type="button"
              className="btn sm ghost"
              style={TOUCH_TARGET_STYLE}
              aria-label={`${a11y.resetView}: ${productName}`}
              onClick={() => requestCamera({ kind: 'reset' })}
            >
              {a11y.resetView}
            </button>
          </div>
        </div>
      )}

      {sceneItems.length > 0 && (
        <SceneErrorBoundary onError={() => setSceneDead(true)}>
          <GalleryScene
            items={sceneItems}
            eventSource={rootRef}
            onReady={onReady}
            onError={onError}
            onContextLost={onContextLost}
          />
        </SceneErrorBoundary>
      )}
    </div>
  );
}

export function CopyShareLinkButton({ locale }: { locale: 'en' | 'ru' }) {
  const c = COPY[locale];
  const [status, setStatus] = useState<'idle' | 'copied' | 'error'>('idle');

  const onCopy = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setStatus('copied');
      window.setTimeout(() => setStatus('idle'), 2500);
    } catch {
      setStatus('error');
      window.setTimeout(() => setStatus('idle'), 2500);
    }
  };

  return (
    <button
      type="button"
      className="btn sm ghost"
      style={TOUCH_TARGET_STYLE}
      onClick={onCopy}
    >
      {status === 'copied' ? c.copied : status === 'error' ? c.copyFailed : c.copyLink}
    </button>
  );
}
