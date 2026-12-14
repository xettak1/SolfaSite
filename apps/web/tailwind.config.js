// Shared Tailwind theme for SolfaSite. Component styles (buttons, cards,
// fields, badges, dialogs) live in /ui.css; Tailwind is used for layout.
tailwind.config = {
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#eef6f6", 100: "#d6e9ea", 200: "#afd3d5", 300: "#7fb6b9", 400: "#4f9498",
          500: "#2f777c", 600: "#1f5f64", 700: "#184c50", 800: "#133d40", 900: "#0e2f32",
        },
        ink: "#15201f",
        muted: "#5b6766",
        line: "#e2e6e6",
        canvas: "#f6f7f7",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
    },
  },
};
