import type { MetadataRoute } from "next";
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "FlaconVault", short_name: "FlaconVault", description: "Check a FlaconVault seal and read the bottle's pass.",
    start_url: "/", display: "standalone", background_color: "#f5f2ec", theme_color: "#f5f2ec",
    icons: [{ src: "/icon.svg", sizes: "any", type: "image/svg+xml" }],
  };
}
