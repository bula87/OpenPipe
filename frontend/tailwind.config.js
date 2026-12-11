/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        cream: {
          50: '#FCFBF8',
          100: '#F7F5F0',
          200: '#EFECE4',
          300: '#E6E0D6',
        },
        coral: {
          50: '#FFF4ED',
          100: '#FFE6D5',
          200: '#FCCCA9',
          400: '#FA9E6B',
          500: '#F7945E',
          600: '#E57A42',
        },
        obsidian: {
          800: '#2E2D2A',
          900: '#21201E',
          950: '#171615',
        },
      },
      boxShadow: {
        soft: '0 8px 24px -10px rgba(30, 29, 27, 0.08)',
        card: '0 2px 10px -2px rgba(30, 29, 27, 0.05)',
      },
    },
  },
  plugins: [],
};
