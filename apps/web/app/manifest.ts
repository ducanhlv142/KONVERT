import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "KONVERT",
    short_name: "KONVERT",
    description: "Convert and edit files. Private, self-hosted.",
    start_url: "/",
    display: "standalone",
    background_color: "#F5F7FA",
    theme_color: "#7357FF",
    icons: [
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "maskable" },
    ],
  };
}
