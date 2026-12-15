/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        cinema: {
          bg: '#0b0f19',
          card: '#131a2a',
          elevated: '#1b2438',
          border: '#26324d',
        },
      },
    },
  },
  plugins: [],
};
