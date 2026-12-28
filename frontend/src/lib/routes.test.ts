import { describe, expect, it } from "vitest";
import { parseRoute, routeHash, type Route } from "./routes";

const base: Route = {
  screen: "explore", exploreTab: "movie", taskGroup: "download", channelTab: "matched", detail: null,
};

describe("route parsing", () => {
  it("uses explore defaults for an empty or unknown hash", () => {
    expect(parseRoute("")).toEqual(base);
    expect(parseRoute("#/unknown/ignored")).toEqual(base);
  });

  it("keeps supported tabs inside their main screen", () => {
    expect(parseRoute("#/channels/unmatched")).toMatchObject({ screen: "channels", channelTab: "unmatched" });
    expect(parseRoute("#/tasks/failed")).toMatchObject({ screen: "tasks", taskGroup: "failed" });
    expect(parseRoute("#/explore/calendar")).toMatchObject({ screen: "explore", exploreTab: "calendar" });
    expect(parseRoute("#/settings/unrelated")).toMatchObject({ screen: "settings" });
  });

  it("accepts only valid movie and TV detail routes", () => {
    expect(parseRoute("#/detail/tv/800123").detail).toEqual({ mediaType: "tv", tmdbId: 800123 });
    expect(parseRoute("#/detail/movie/0").detail).toBeNull();
    expect(parseRoute("#/detail/movie/1.5")).toEqual(base);
    expect(parseRoute("#/detail/movie/1e309")).toEqual(base);
    expect(parseRoute("#/detail/movie/not-a-number")).toEqual(base);
    expect(parseRoute("#/detail/person/20").detail).toBeNull();
  });

  it("round-trips screen routes and details", () => {
    const routes: Route[] = [
      { ...base, screen: "channels", channelTab: "processed" },
      { ...base, screen: "tasks", taskGroup: "upload" },
      { ...base, screen: "settings" },
      { ...base, detail: { mediaType: "movie", tmdbId: 900002 } },
    ];
    for (const route of routes) expect(parseRoute(routeHash(route))).toEqual(route);
  });
});
