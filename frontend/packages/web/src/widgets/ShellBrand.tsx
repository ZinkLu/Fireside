import { useEffect, useState } from "react";
import { Link } from "react-router";
import { useActiveStory, type ActiveStory } from "../features/themes/activeTheme";
import { Icon } from "../shared/ui/Icon";

function StoryName({ story, isAuthor }: { story: ActiveStory; isAuthor: boolean }) {
  const identity = story.identity;
  if (!identity) return null;
  const same = identity.worldName === identity.title;
  return <>
    {isAuthor ? <Link className="brand-back" to="/" aria-label="返回首页">‹</Link> : <span className="brand-back" />}
    <div className="brand-story-name">
      {same ? <Link className="brand-world" to={`/channels/${story.channelId}`} title={identity.title}>{identity.title}</Link> : <>
        {isAuthor ? <Link className="brand-world" to={`/worlds/${identity.worldId}`} title={identity.worldName}>{identity.worldName}</Link> : <span className="brand-world" title={identity.worldName}>{identity.worldName}</span>}
        <Link className="brand-story-title" to={`/channels/${story.channelId}`} title={identity.title}>{identity.title}</Link>
      </>}
    </div>
  </>;
}

/** Both brand modes occupy the same fixed grid cell; departing links are inert. */
export function ShellBrand({ inStory, isAuthor }: { inStory: boolean; isAuthor: boolean }) {
  const active = useActiveStory();
  const next = inStory && active?.identity ? active : null;
  const [layers, setLayers] = useState<{ current: ActiveStory | null; previous: ActiveStory | null }>({ current: next, previous: null });
  if (next !== layers.current) setLayers({ current: next, previous: layers.current?.channelId !== next?.channelId ? layers.current : layers.previous });
  useEffect(() => {
    if (!layers.previous) return;
    const timer = setTimeout(() => { setLayers(value => ({ ...value, previous: null })); }, 240);
    return () => { clearTimeout(timer); };
  }, [layers.previous]);
  const library = <><span className="brand-mark"><Icon name="flame" size={24} /></span><span>Fireside</span></>;
  return <div className={`shell-brand${next ? " is-story" : ""}`}>
    <div className="brand-library" aria-hidden={Boolean(next)} inert={Boolean(next)}>{isAuthor ? <Link className="brand" to="/">{library}</Link> : <div className="brand">{library}</div>}</div>
    {layers.previous ? <div className="brand-story is-leaving" key={`old-${layers.previous.channelId}`} aria-hidden inert><StoryName story={layers.previous} isAuthor={isAuthor} /></div> : null}
    {next ? <div className="brand-story is-current" key={next.channelId}><StoryName story={next} isAuthor={isAuthor} /></div> : null}
  </div>;
}
