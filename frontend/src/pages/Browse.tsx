import { Link } from "react-router-dom";
import { Empty } from "../components/ui";

export default function BrowsePage() {
  return (
    <div className="page">
      <h1>Browse</h1>
      <Empty title="No sources yet">
        <p>Searching and downloading from manga sources arrives in the next phase (MangaDex first).</p>
        <p>Meanwhile, upload your own files from the <Link to="/">Library</Link>, or tick “Whole server” there to see what others added.</p>
      </Empty>
    </div>
  );
}
