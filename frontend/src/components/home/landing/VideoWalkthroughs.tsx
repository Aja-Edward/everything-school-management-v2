import React, { useState } from 'react';
import { Play } from 'lucide-react';

// Short walkthroughs from the Nuventa YouTube channel, played on the page.
// Until someone presses play only the thumbnail loads, so the homepage stays
// fast on mobile data; the player comes from youtube-nocookie.com, which sets
// no YouTube cookies for visitors who never press play.
const VIDEOS = [
  {
    id: 'LFgmYN6D29k',
    title: 'How teachers record scores',
    body: 'Enter CA and exam scores for a whole class on one screen. Totals, grades and positions work themselves out.',
  },
  {
    id: 'qyVNvI4SDsE',
    title: 'How parents and students check results',
    body: 'Log in to the school portal and view or download the term report card, from any phone.',
  },
];

const VideoCard: React.FC<{ id: string; title: string; body: string }> = ({ id, title, body }) => {
  const [playing, setPlaying] = useState(false);

  return (
    <figure className="rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-900 overflow-hidden shadow-sm">
      <div className="relative aspect-video bg-gray-900">
        {playing ? (
          <iframe
            src={`https://www.youtube-nocookie.com/embed/${id}?autoplay=1&rel=0&modestbranding=1&playsinline=1`}
            title={title}
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
            allowFullScreen
            className="absolute inset-0 w-full h-full"
          />
        ) : (
          <button
            type="button"
            onClick={() => setPlaying(true)}
            aria-label={`Play video: ${title}`}
            className="group absolute inset-0 w-full h-full focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-400"
          >
            <img
              src={`https://i.ytimg.com/vi/${id}/hqdefault.jpg`}
              alt=""
              loading="lazy"
              className="w-full h-full object-cover opacity-90 group-hover:opacity-100 transition-opacity"
            />
            <span className="absolute inset-0 flex items-center justify-center">
              <span className="w-16 h-16 rounded-full bg-red-600 group-hover:bg-red-700 text-white flex items-center justify-center shadow-lg transition-colors">
                <Play className="w-7 h-7 ml-1 fill-current" aria-hidden="true" />
              </span>
            </span>
          </button>
        )}
      </div>
      <figcaption className="p-5">
        <h3 className="text-base font-semibold text-gray-900 dark:text-white">{title}</h3>
        <p className="mt-1.5 text-sm text-gray-600 dark:text-gray-400 leading-relaxed">{body}</p>
        <a
          href={`https://www.youtube.com/watch?v=${id}`}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-block mt-3 text-xs font-medium text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200 hover:underline"
        >
          Watch on YouTube
        </a>
      </figcaption>
    </figure>
  );
};

const VideoWalkthroughs: React.FC = () => (
  <section id="see-it-in-action" className="bg-gray-50 dark:bg-gray-900/40 py-16 sm:py-20 scroll-mt-16" aria-labelledby="videos-title">
    <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
      <div className="max-w-2xl mb-10">
        <p className="text-xs font-semibold text-blue-600 dark:text-blue-400 tracking-widest uppercase mb-2">See it in action</p>
        <h2 id="videos-title" className="text-2xl sm:text-3xl font-semibold text-gray-900 dark:text-white">
          Results, from the teacher's scores to the parent's phone
        </h2>
      </div>

      <div className="grid md:grid-cols-2 gap-6">
        {VIDEOS.map((v) => <VideoCard key={v.id} {...v} />)}
      </div>
    </div>
  </section>
);

export default VideoWalkthroughs;
