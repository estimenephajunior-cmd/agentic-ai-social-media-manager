import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // OneDrive/AV can occasionally lock files inside `.next` on Windows, causing EBUSY during builds.
  // Using a custom output directory avoids collisions with an existing locked `.next` folder.
  distDir: ".next-build",
};

export default nextConfig;
