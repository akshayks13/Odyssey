export const siteUrl = process.env.ODYSSEY_SITE_URL?.trim()
  ? new URL(process.env.ODYSSEY_SITE_URL).origin
  : undefined;
