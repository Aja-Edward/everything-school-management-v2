import React from 'react';
import { Link } from 'react-router-dom';
import { HandCoins } from 'lucide-react';

/**
 * Floating "Earn with us" button on the platform homepage, bottom-left so it
 * does not sit on the WhatsApp button (bottom-right). Goes to the affiliate
 * application page.
 */
// The aside is a landmark, so screen-reader users can find the button.
const AffiliateButton: React.FC = () => (
  <aside aria-label="Affiliate programme">
    <Link
      to="/affiliate"
      className="fixed bottom-5 left-5 z-40 inline-flex items-center gap-2 pl-3 pr-4 py-3 rounded-full bg-amber-500 hover:bg-amber-600 text-gray-900 text-sm font-semibold shadow-lg focus:outline-none focus:ring-4 focus:ring-amber-300"
    >
      <HandCoins className="w-5 h-5" aria-hidden="true" />
      <span>Earn with us</span>
    </Link>
  </aside>
);

export default AffiliateButton;
