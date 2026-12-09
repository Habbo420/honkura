import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Layout from "./components/Layout";
import { Spinner } from "./components/ui";
import LoginPage from "./pages/Login";
import LibraryPage from "./pages/Library";
import SeriesPage from "./pages/SeriesPage";
import BookPage from "./pages/BookPage";
import BrowsePage from "./pages/Browse";
import SourceSeriesPage from "./pages/SourceSeries";
import DownloadsPage from "./pages/Downloads";
import SettingsPage from "./pages/Settings";
import ExtensionsPage from "./pages/Extensions";
import OfflinePage from "./pages/Offline";
import { useOnline } from "./offline";

// The readers pull in big libraries (EPUB and PDF engines), so load them only when needed.
const ChapterReader = lazy(() => import("./pages/ChapterReader"));
const BookReader = lazy(() => import("./pages/BookReader"));
const PdfReader = lazy(() => import("./pages/PdfReader"));

/** The library, or (with no connection) the titles saved on this device. */
function Home() {
  return useOnline() ? <LibraryPage /> : <Navigate to="/offline" replace />;
}

export default function App() {
  const { user, loading } = useAuth();
  if (loading) return <Spinner full />;
  if (!user) return <LoginPage />;

  return (
    <Suspense fallback={<Spinner full />}>
      <Routes>
        <Route path="/read/chapter/:chapterId" element={<ChapterReader />} />
        <Route path="/read/book/:bookId" element={<BookReader />} />
        <Route path="/read/pdf/:bookId" element={<PdfReader />} />
        <Route element={<Layout />}>
          <Route index element={<Home />} />
          <Route path="/series/:id" element={<SeriesPage />} />
          <Route path="/books/:id" element={<BookPage />} />
          <Route path="/browse" element={<BrowsePage />} />
          <Route path="/browse/:sourceId/series" element={<SourceSeriesPage />} />
          <Route path="/downloads" element={<DownloadsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/extensions" element={<ExtensionsPage />} />
          <Route path="/offline" element={<OfflinePage />} />
          <Route path="/browse/extensions" element={<Navigate to="/extensions" replace />} />
          <Route path="/settings/extensions" element={<Navigate to="/extensions" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
