import { Route, Routes } from "react-router-dom";
import { useSession } from "./auth/session";
import { Layout } from "./components/Layout";
import { Ask } from "./pages/Ask";
import { Documents } from "./pages/Documents";
import { NotFound } from "./pages/NotFound";
import { SearchLab } from "./pages/SearchLab";
import { SignIn } from "./pages/SignIn";
import { Usage } from "./pages/Usage";

export function App() {
  const { loading, error, me } = useSession();

  if (loading) {
    return (
      <div className="signin">
        <span className="spinner" aria-label="Loading" />
      </div>
    );
  }
  if (error && !me) {
    return (
      <div className="signin">
        <div className="notice notice-danger" style={{ maxWidth: 520 }}>
          {error}
        </div>
      </div>
    );
  }
  if (!me) return <SignIn />;

  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Ask />} />
        <Route path="/documents" element={<Documents />} />
        <Route path="/search" element={<SearchLab />} />
        <Route path="/usage" element={<Usage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Layout>
  );
}
