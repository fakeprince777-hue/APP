import { BrowserRouter, Routes, Route } from "react-router-dom";
import { Toaster } from "sonner";
import "@/App.css";
import Dashboard from "@/pages/Dashboard";
import BridgeInstall from "@/pages/BridgeInstall";

export default function App() {
  return (
    <div className="App min-h-screen bg-[#0A0A0A] text-white">
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/bridge" element={<BridgeInstall />} />
        </Routes>
      </BrowserRouter>
      <Toaster
        theme="dark"
        position="bottom-right"
        toastOptions={{
          style: {
            background: "#0A0A0A",
            border: "1px solid rgba(255,255,255,0.14)",
            borderRadius: 2,
            fontFamily: "JetBrains Mono, ui-monospace, monospace",
            fontSize: 12,
            color: "#fff",
          },
        }}
      />
    </div>
  );
}
