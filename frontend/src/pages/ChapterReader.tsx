import { lazy, Suspense } from "react";
import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, type ChapterDetail } from "../api";
import { ErrorBox, Spinner } from "../components/ui";

const MangaReader = lazy(() => import("./MangaReader"));
const NovelReader = lazy(() => import("./NovelReader"));

/** One address for every chapter: manga opens the page reader, novels open the text reader. */
export default function ChapterReader() {
  const chapterId = Number(useParams().chapterId);
  const chapter = useQuery({ queryKey: ["chapter", chapterId], queryFn: () => api<ChapterDetail>(`/chapters/${chapterId}`) });
  if (chapter.error) return <div className="reader-error"><ErrorBox error={chapter.error} /></div>;
  if (!chapter.data) return <div className="reader"><Spinner full /></div>;
  return <Suspense fallback={<div className="reader"><Spinner full /></div>}>
    {chapter.data.media === "novel" ? <NovelReader chapterId={chapterId} /> : <MangaReader />}
  </Suspense>;
}
