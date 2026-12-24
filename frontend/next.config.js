/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  webpack: (config) => {
    // CopilotKit lists the map library as an optional extra. This app draws no
    // maps, so tell the bundler to skip it instead of failing the build.
    config.resolve.alias = { ...config.resolve.alias, "maplibre-gl": false };
    return config;
  },
}

module.exports = nextConfig
