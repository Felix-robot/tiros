/* 发现 group: the feed, posts and comments, the composer, channels, topics, bookmarks and search. */
import "./feed.css"
import { defineScreens } from "../../core/nav"
import { ChannelScreen, ChannelsScreen, ChJoinedScreen } from "./ChannelScreens"
import { ComposeScreen } from "./ComposeScreen"
import { FeedScreen } from "./FeedScreen"
import { SavedScreen, TopicScreen } from "./Lists"
import { PostScreen } from "./PostScreen"
import { SearchScreen } from "./SearchScreen"

defineScreens({
  feed: { C: FeedScreen, cls: () => "feed-scr" },
  post: { C: PostScreen, cls: () => "post-scr" },
  compose: { C: ComposeScreen, cls: () => "compose-scr" },
  channels: { C: ChannelsScreen, cls: () => "channels-scr" },
  chjoined: { C: ChJoinedScreen },
  channel: { C: ChannelScreen, cls: () => "channel-scr" },
  topic: { C: TopicScreen },
  saved: { C: SavedScreen },
  search: { C: SearchScreen },
})
