/** @type {import('next').NextConfig} */
const nextConfig = {
  async headers() {
    return [
      {
        source: '/:path*',
        headers: [
          {
            key: 'Cache-Control',
            value: 'no-cache, no-store, must-revalidate',
          },
        ],
      },
    ];
  },
  allowedDevOrigins: [
    'bb7a40fb-bc50-4259-983d-ab4ffa2915d0-00-vjcxa7fv6foc.pike.replit.dev',
    '127.0.0.1',
    'localhost',
  ],
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: 'http://localhost:8080/:path*',
      },
    ];
  },
};

module.exports = nextConfig;
