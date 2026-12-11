import type { ImageView } from "@fireside/api-client";
import { useMediaQuery } from "@fireside/ui";
import { useEffect, useState } from "react";
import { backdropSrcSet, stageImageUrl } from "@/entities/media";
import type { ActiveSpeaker } from "./tableVisuals";

// A cover-fitted landscape on a tall screen needs enough pixels for its height as well.
const BACKDROP_SIZES = "max(100vw, 160dvh)";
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
  { durationMs, character, srcset, sizes }: { durationMs: number; character: boolean; srcset?: (image: ImageView) => string | undefined; sizes?: string },
) {
  const [state, setState] = useState<TransitionState<T>>({ current: null, leaving: null });

  // Clear immediately when target becomes absent so the previous plate can fade out.
  if (target === null && state.current !== null) {
    setState({ current: null, leaving: state.current });
  }

  const targetImage = target ? imageOf(target) : null;
  const targetKey = targetImage ? stageImageUrl(targetImage, character) : null;
  const currentKey = state.current ? stageImageUrl(imageOf(state.current), character) : null;
  const leavingKey = state.leaving ? stageImageUrl(imageOf(state.leaving), character) : null;

  useEffect(() => {
    if (!target || !targetImage || !targetKey || targetKey === currentKey) return;
    let cancelled = false;
    const preloader = new Image();

    if (sizes) preloader.sizes = sizes;

    const candidates = srcset?.(targetImage);

    if (candidates) preloader.srcset = candidates;
    preloader.src = targetKey;
    preloader.decoding = "async";

    void preloader.decode().then(() => {
      if (cancelled) return;
      setState((prev) => {
        if (prev.current && stageImageUrl(imageOf(prev.current), character) === targetKey) return prev;

        return { current: target, leaving: prev.current };
      });
    }, () => {
      if (cancelled) return;
      setState({ current: null, leaving: null });
    });

    return () => { cancelled = true; };
  }, [target, targetImage, targetKey, currentKey, imageOf, sizes, srcset, character]);

  useEffect(() => {
    if (!leavingKey) return;

    const timer = setTimeout(() => {
      setState((prev) => prev.leaving && stageImageUrl(imageOf(prev.leaving), character) === leavingKey ? { ...prev, leaving: null } : prev);
    }, durationMs);

    return () => { clearTimeout(timer); };
  }, [leavingKey, imageOf, durationMs, character]);

  const clear = () => { setState({ current: null, leaving: null }); };

  return { current: state.current, leaving: state.leaving, clear };
}

const identityImage = (image: ImageView): ImageView => image;
const speakerImage = (speaker: ActiveSpeaker): ImageView => speaker.image;

/**
 * Shared table backdrop. Decode before crossfading, including when browsing earlier scenes.
 */
export function SceneBackdrop({ image }: { image: ImageView | null }) {
  const { current, leaving, clear } = useCrossfadeImage(image, identityImage, {
    durationMs: CROSSFADE_MS,
    character: false,
    srcset: backdropSrcSet,
    sizes: BACKDROP_SIZES,
  });

  if (!current && !leaving) return null;

  return (
    <div data-testid="table-backdrop" className="fs-table-backdrop" aria-hidden="true">
      {leaving ? (
        <img
          key={`leave:${leaving.key}`}
          data-testid="table-backdrop-img" data-leaving="true" className="fs-table-backdrop__img is-leaving"
          src={stageImageUrl(leaving, false)}
          srcSet={backdropSrcSet(leaving)}
          sizes={BACKDROP_SIZES}
          alt=""
          decoding="async"
        />
      ) : null}
      {current ? (
        <img
          key={`enter:${current.key}`}
          data-testid="table-backdrop-img" className="fs-table-backdrop__img is-entering"
          src={stageImageUrl(current, false)}
          srcSet={backdropSrcSet(current)}
          sizes={BACKDROP_SIZES}
          fetchPriority="high"
          alt=""
          decoding="async"
          onError={clear}
        />
      ) : null}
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
    character: true,
  });

  if (!wideDesktop || (!current && !leaving)) return null;

  return (
    <div data-testid="table-portrait" className="fs-table-portrait" aria-hidden="true">
      {leaving ? (
        <img
          key={`leave:${leaving.image.key}`}
          data-testid="table-portrait-img" data-leaving="true" className="fs-table-portrait__img is-leaving"
          src={stageImageUrl(leaving.image, true)}
          alt=""
          decoding="async"
        />
      ) : null}
      {current ? (
        <img
          key={`enter:${current.image.key}`}
          data-testid="table-portrait-img" className="fs-table-portrait__img is-entering"
          src={stageImageUrl(current.image, true)}
          alt=""
          decoding="async"
          onError={clear}
        />
      ) : null}
    </div>
  );
}
