export default process.env.NEXT_PUBLIC_JUDGE_DEMO === "1" ? {
  output: "export",
  experimental: { cpus: 1 },
} : {
  devIndicators: false,
  compress: false,
  experimental: { cpus: 1 },
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination:
          (process.env.API_INTERNAL_URL || "http://127.0.0.1:8000") +
          "/api/v1/:path*",
      },
      {
        source:
          "/:view(present|fleet|business|lab|memory|benchmarks|governance|incidents)",
        destination: "/",
      },
      { source: "/incidents/:id", destination: "/" },
    ];
  },
};
