import type { MetadataRoute } from "next";

export default function sitemap(): MetadataRoute.Sitemap {
  const configuredUrl = process.env.NEXT_PUBLIC_SITE_URL?.trim().replace(/\/$/, "");
  if (!configuredUrl || configuredUrl.includes("example.com")) {
    return [];
  }
  const now = new Date();
  return [
    { url: `${configuredUrl}/`, lastModified: now, changeFrequency: "weekly", priority: 1.0 },
    { url: `${configuredUrl}/explorer`, lastModified: now, changeFrequency: "weekly", priority: 0.9 },
  ];
}
