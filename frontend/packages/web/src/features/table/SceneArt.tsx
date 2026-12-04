import type { ImageView } from "@fireside/api-client";
import { useMediaQuery } from "@fireside/ui";
import { useEffect, useState } from "react";
import { backdropSrcSet, mediaImageUrl } from "../../shared/api/mediaImage";
import type { ActiveSpeaker } from "./tableVisuals";

const BACKDROP_SIZES = "(min-width: 1100px) calc(100vw - 616px), 100vw";
const CROSSFADE_MS = 520;
const PORTRAIT_FADE_MS = 380;

interface TransitionState<T> {
  current: T | null;
  leaving: T | null;
}

/**
 * Decode an incoming image offscreen before crossfading it in, and clear the leaving plate
 * after the CSS transition finishes. Falls back cleanly to null on decode error.
 */
function useCrossfadeImage<T>(
  target: T | null,
  imageOf: (item: T) => ImageView,
  { durationMs, srcset, sizes }: { durationMs: number; srcset?: (image: ImageView) => string; sizes?: string },
) {
  const [state, setState] = useState<TransitionState<T>>({ current: null, leaving: null });

  // Clear immediately when target becomes absent so the previous plate can fade out.
  if (target === null && state.current !== null) {
    setState({ current: null, leaving: state.current });
  }

  const targetImage = target ? imageOf(target) : null;
  const targetKey = targetImage?.key ?? null;
  const currentKey = state.current ? imageOf(state.current).key : null;
  const leavingKey = state.leaving ? imageOf(state.leaving).key : null;

  useEffect(() => {
    if (!target || !targetImage || targetKey === currentKey) return;
    let cancelled = false;
    const preloader = new Image();

    if (sizes) preloader.sizes = sizes;

    if (srcset) preloader.srcset = srcset(targetImage);
    preloader.src = mediaImageUrl(targetImage.key, "medium");
    preloader.decoding = "async";

    void preloader.decode().then(() => {
      if (cancelled) return;
      setState((prev) => {
        if (prev.current && imageOf(prev.current).key === targetImage.key) return prev;

        return { current: target, leaving: prev.current };
      });
    }, () => {
      if (cancelled) return;
      setState({ current: null, leaving: null });
    });

    return () => { cancelled = true; };
  }, [target, targetImage, targetKey, currentKey, imageOf, sizes, srcset]);

  useEffect(() => {
    if (!leavingKey) return;

    const timer = setTimeout(() => {
      setState((prev) => prev.leaving && imageOf(prev.leaving).key === leavingKey ? { ...prev, leaving: null } : prev);
    }, durationMs);

    return () => { clearTimeout(timer); };
  }, [leavingKey, imageOf, durationMs]);

  const clear = () => { setState({ current: null, leaving: null }); };

  return { current: state.current, leaving: state.leaving, clear };
}

const identityImage = (image: ImageView): ImageView => image;
const speakerImage = (speaker: ActiveSpeaker): ImageView => speaker.image;

/**
 * Desktop main-column scene backdrop with img.decode(), 500ms crossfade, wide/medium srcset,
 * fetchPriority="high", and automatic fallback to the paper ground on failure or absence.
 */
export function SceneBackdrop({ image }: { image: ImageView | null }) {
  const { current, leaving, clear } = useCrossfadeImage(image, identityImage, {
    durationMs: CROSSFADE_MS,
    srcset: backdropSrcSet,
    sizes: BACKDROP_SIZES,
  });

  if (!current && !leaving) return null;

  return (
    <div className="fs-table-backdrop" aria-hidden="true">
      {leaving ? (
        <img
          key={`leave:${leaving.key}`}
          className="fs-table-backdrop__img is-leaving"
          src={mediaImageUrl(leaving.key, "medium")}
          srcSet={backdropSrcSet(leaving)}
          sizes={BACKDROP_SIZES}
          alt=""
          decoding="async"
        />
      ) : null}
      {current ? (
        <img
          key={`enter:${current.key}`}
          className="fs-table-backdrop__img is-entering"
          src={mediaImageUrl(current.key, "medium")}
          srcSet={backdropSrcSet(current)}
          sizes={BACKDROP_SIZES}
          fetchPriority="high"
          alt=""
          decoding="async"
          onError={clear}
        />
      ) : null}
      <div className="fs-table-backdrop__scrim" />
    </div>
  );
}

/** Mobile top scene banner loading only the medium rendition and hiding cleanly when absent or broken. */
export function MobileSceneBanner({ image }: { image: ImageView | null }) {
  const [failedKey, setFailedKey] = useState<string | null>(null);

  if (!image || failedKey === image.key) return null;

  return (
    <div className="fs-phone-banner" aria-hidden="true">
      <img
        key={image.key}
        src={mediaImageUrl(image.key, "medium")}
        fetchPriority="high"
        decoding="async"
        alt=""
        width={image.width}
        height={image.height}
        onError={() => { setFailedKey(image.key); }}
      />
    </div>
  );
}

/**
 * Wide-desktop (>1360px) right-margin standing portrait for the active speaker.
 * Never loads below 1361px so narrow screens and mobile spend zero bytes on full portraits.
 */
export function StandingPortrait({ speaker }: { speaker: ActiveSpeaker | null }) {
  const wideDesktop = useMediaQuery("(min-width: 1361px)");

  const { current, leaving, clear } = useCrossfadeImage(wideDesktop ? speaker : null, speakerImage, {
    durationMs: PORTRAIT_FADE_MS,
  });

  if (!wideDesktop || (!current && !leaving)) return null;

  return (
    <div className="fs-table-portrait" aria-hidden="true">
      {leaving ? (
        <img
          key={`leave:${leaving.image.key}`}
          className="fs-table-portrait__img is-leaving"
          src={mediaImageUrl(leaving.image.key, "medium")}
          alt=""
          decoding="async"
        />
      ) : null}
      {current ? (
        <img
          key={`enter:${current.image.key}`}
          className="fs-table-portrait__img is-entering"
          src={mediaImageUrl(current.image.key, "medium")}
          alt=""
          decoding="async"
          onError={clear}
        />
      ) : null}
    </div>
  );
}
