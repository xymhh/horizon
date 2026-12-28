import { Film, Heart } from "lucide-react";

type Message = Record<string, any>;

export interface ChannelMessageCardProps {
  item: Message;
  title: string;
  rawTitle: string;
  channelTime: string;
  badgeLabel: string;
  badgeKind: string;
  subscribed: boolean;
  onOpen: () => void;
}

export function ChannelMessageCard({ item, title, rawTitle, channelTime, badgeLabel, badgeKind, subscribed, onOpen }: ChannelMessageCardProps) {
  return <article className={`message-row ${item.match_status === "needs_confirmation" ? "needs-confirmation" : ""}`}>
    <button type="button" className="message-card-main" onClick={onOpen} aria-label={`打开频道消息操作：${title}`}>
      <span className="message-poster">
        {item.poster_url ? <img src={item.poster_url} alt="" loading="lazy" /> : <Film aria-hidden="true" />}
      </span>
      <span className="message-copy">
        <span className="message-title-line">
          <b>{title}</b>
          {item.tmdb_id && subscribed && <span className="message-sub on"><Heart fill="currentColor" />已订阅</span>}
        </span>
        <span className="message-raw">{rawTitle}</span>
        <small className="message-channel-time">{channelTime}</small>
      </span>
    </button>
    <div className="message-side">
      <em className={`process-badge ${badgeKind}`}>{badgeLabel}</em>
      <button type="button" className="message-open-action" onClick={onOpen}>查看操作</button>
    </div>
  </article>;
}
