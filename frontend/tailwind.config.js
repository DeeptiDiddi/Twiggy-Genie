/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#F7F6F2",
        surface: "#FFFFFF",
        ink: {
          DEFAULT: "#17201C",
          muted: "#5B6861",
          subtle: "#849089",
        },
        line: {
          DEFAULT: "#E6E4DC",
          strong: "#D5D2C7",
        },
        forest: {
          50: "#EEF5F2",
          100: "#D7EAE3",
          200: "#B0D5C8",
          300: "#7EB7A4",
          400: "#4A907A",
          500: "#286B57",
          600: "#1B4D3E",
          700: "#143A2F",
          800: "#0F2B23",
          900: "#0A1E18",
        },
        brand: {
          50: "#FDF3EC",
          100: "#FAE2D1",
          200: "#F4C29F",
          300: "#ECA06C",
          400: "#E48042",
          500: "#D96B27",
          600: "#C2591B",
          700: "#9E4615",
        },
      },
      fontFamily: {
        sans: ["'Plus Jakarta Sans'", "Inter", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
      },
      boxShadow: {
        soft: "0 1px 2px rgba(20, 58, 47, 0.04), 0 6px 20px -10px rgba(20, 58, 47, 0.08)",
        elevated: "0 2px 6px rgba(20, 58, 47, 0.06), 0 16px 36px -14px rgba(20, 58, 47, 0.14)",
      },
    },
  },
  plugins: [],
};
