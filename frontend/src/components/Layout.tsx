import React, { useEffect, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Activity,
  BookOpen,
  ChevronDown,
  ChevronUp,
  Cpu,
  Download,
  KeyRound,
  Lock,
  LogOut,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Workflow,
} from 'lucide-react';
import { api } from '../api/client';
import { LanguageSwitcher } from './LanguageSwitcher';
import { ChangePasswordModal } from './ChangePasswordModal';
import { usePwaInstall } from '../hooks/usePwaInstall';
import { useI18n, type TranslationKey } from '../i18n';

const NAV: { to: string; labelKey: TranslationKey; shortLabelKey: TranslationKey; icon: React.ComponentType<{ className?: string }> }[] = [
  { to: '/pipelines', labelKey: 'nav.pipelines', shortLabelKey: 'nav.pipelinesShort', icon: Workflow },
  { to: '/playground', labelKey: 'nav.chat', shortLabelKey: 'nav.chatShort', icon: MessageSquare },
  { to: '/knowledge-bases', labelKey: 'nav.knowledgeBases', shortLabelKey: 'nav.knowledgeBasesShort', icon: BookOpen },
  { to: '/providers', labelKey: 'nav.providers', shortLabelKey: 'nav.providersShort', icon: Cpu },
  { to: '/api-keys', labelKey: 'nav.apiKeys', shortLabelKey: 'nav.apiKeysShort', icon: KeyRound },
  { to: '/runs', labelKey: 'nav.runs', shortLabelKey: 'nav.runsShort', icon: Activity },
];

const DESKTOP_NAV_STORAGE_KEY = 'openpipe_desktop_nav_open';

export const Layout: React.FC = () => {
  const { t } = useI18n();
  const { canInstall, install } = usePwaInstall();
  const location = useLocation();
  const isMobileImmersiveChat =
    location.pathname.startsWith('/playground') && new URLSearchParams(location.search).has('session');

  // Desktop left sidebar open/hidden state (persisted)
  const [desktopNavOpen, setDesktopNavOpen] = useState<boolean>(() => {
    try {
      return localStorage.getItem(DESKTOP_NAV_STORAGE_KEY) !== 'false';
    } catch {
      return true;
    }
  });

  // Mobile immersive chat revealed menu states (revealed via edge swipe or edge handle)
  const [mobileTopOpen, setMobileTopOpen] = useState(false);
  const [mobileBottomOpen, setMobileBottomOpen] = useState(false);
  const [pwdModalOpen, setPwdModalOpen] = useState(false);

  const gestureRef = useRef<{
    active: boolean;
    startX: number;
    startY: number;
    zone: 'top' | 'bottom' | 'dismiss_top' | 'dismiss_bottom' | null;
  }>({ active: false, startX: 0, startY: 0, zone: null });

  const toggleDesktopNav = (next: boolean) => {
    setDesktopNavOpen(next);
    try {
      localStorage.setItem(DESKTOP_NAV_STORAGE_KEY, String(next));
    } catch {
      // ignore storage quota errors
    }
  };

  // Reset revealed mobile menus whenever route changes
  useEffect(() => {
    setMobileTopOpen(false);
    setMobileBottomOpen(false);
  }, [location.pathname]);

  const beginEdgeGesture = (clientX: number, clientY: number) => {
    if (!isMobileImmersiveChat || window.innerWidth >= 768) {
      gestureRef.current.active = false;
      return;
    }
    const vh = window.innerHeight;
    let zone: 'top' | 'bottom' | 'dismiss_top' | 'dismiss_bottom' | null = null;
    if (mobileTopOpen && clientY <= 120) {
      zone = 'dismiss_top';
    } else if (mobileBottomOpen && clientY >= vh - 120) {
      zone = 'dismiss_bottom';
    } else if (!mobileTopOpen && clientY <= 56) {
      zone = 'top';
    } else if (!mobileBottomOpen && clientY >= vh - 64) {
      zone = 'bottom';
    }
    gestureRef.current = {
      active: zone !== null,
      startX: clientX,
      startY: clientY,
      zone,
    };
  };

  const evaluateEdgeGesture = (clientX: number, clientY: number) => {
    const g = gestureRef.current;
    if (!g.active || !g.zone) return;
    const dx = clientX - g.startX;
    const dy = clientY - g.startY;
    if (Math.abs(dy) < Math.abs(dx) * 1.1) return;

    if (g.zone === 'top' && dy >= 36) {
      setMobileTopOpen(true);
      g.active = false;
    } else if (g.zone === 'bottom' && dy <= -36) {
      setMobileBottomOpen(true);
      g.active = false;
    } else if (g.zone === 'dismiss_top' && dy <= -28) {
      setMobileTopOpen(false);
      g.active = false;
    } else if (g.zone === 'dismiss_bottom' && dy >= 28) {
      setMobileBottomOpen(false);
      g.active = false;
    }
  };

  const endEdgeGesture = () => {
    gestureRef.current.active = false;
  };

  const handleSignOut = async () => {
    try {
      await api.post('/api/v1/auth/logout');
    } catch {
      // ignore network errors on sign out
    }
    window.dispatchEvent(new CustomEvent('openpipe:logged-out'));
  };

  return (
    <div
      className="flex flex-col md:flex-row h-[100dvh] w-screen overflow-hidden bg-[#F7F5F0] text-[#1E1D1B] relative"
      onTouchStart={(e) => {
        if (e.touches.length === 1) {
          beginEdgeGesture(e.touches[0].clientX, e.touches[0].clientY);
        }
      }}
      onTouchMove={(e) => {
        if (e.touches.length === 1) {
          evaluateEdgeGesture(e.touches[0].clientX, e.touches[0].clientY);
        }
      }}
      onTouchEnd={endEdgeGesture}
      onTouchCancel={endEdgeGesture}
      onPointerDown={(e) => {
        if (e.pointerType !== 'touch') {
          beginEdgeGesture(e.clientX, e.clientY);
        }
      }}
      onPointerMove={(e) => {
        if (e.pointerType !== 'touch' && e.buttons === 1) {
          evaluateEdgeGesture(e.clientX, e.clientY);
        }
      }}
      onPointerUp={endEdgeGesture}
    >
      {/* Desktop Warm Alabaster Sidebar */}
      {desktopNavOpen && (
        <aside className="hidden md:flex w-60 shrink-0 border-r border-[#EAE4DA] bg-[#F2EFE8] flex-col">
          <div className="px-4 py-5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-3 min-w-0">
              <img
                src="/icon.svg?v=2"
                alt="OpenPipe"
                className="w-9 h-9 rounded-2xl shadow-soft shrink-0"
              />
              <div className="min-w-0">
                <div className="text-sm font-bold tracking-tight text-[#1E1D1B] truncate">OpenPipe</div>
                <div className="text-[11px] text-[#7A746B] truncate">Pipeline Studio</div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => toggleDesktopNav(false)}
              title={t('nav.hideSidebar')}
              aria-label={t('nav.hideSidebar')}
              className="p-2 rounded-full border border-transparent hover:border-[#EAE4DA] hover:bg-white text-[#7A746B] hover:text-[#1E1D1B] transition-colors shrink-0"
            >
              <PanelLeftClose className="w-4 h-4" />
            </button>
          </div>

          <nav className="flex-1 px-3 py-1 space-y-1">
            {NAV.map(({ to, labelKey, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-3.5 py-2.5 rounded-2xl text-sm font-medium transition-all ${
                    isActive
                      ? 'bg-white text-[#1E1D1B] shadow-card border border-[#EAE4DA]'
                      : 'text-[#6E6A63] hover:text-[#1E1D1B] hover:bg-white/60'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <span
                      className={`w-7 h-7 rounded-xl flex items-center justify-center transition-colors ${
                        isActive ? 'bg-[#F7945E] text-[#1E1D1B]' : 'bg-[#EAE4DA]/70 text-[#6E6A63]'
                      }`}
                    >
                      <Icon className="w-4 h-4 shrink-0" />
                    </span>
                    <span>{t(labelKey)}</span>
                  </>
                )}
              </NavLink>
            ))}
          </nav>

          <div className="p-4 space-y-2.5">
            {canInstall && (
              <button
                type="button"
                onClick={install}
                className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-2xl bg-[#21201E] hover:bg-[#32302D] text-[#F7945E] text-xs font-semibold shadow-card transition-colors cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                <span>{t('nav.installApp')}</span>
              </button>
            )}
            <LanguageSwitcher />
            <div className="rounded-2xl bg-white border border-[#EAE4DA] px-3.5 py-2.5 flex items-center justify-between text-[11px] shadow-card">
              <span className="text-[#7A746B] font-medium">{t('nav.gatewayPrefix')}</span>
              <code className="text-[#E57A42] bg-[#FFF4ED] border border-[#FCCCA9]/70 px-2 py-0.5 rounded-full font-semibold">
                /v1
              </code>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setPwdModalOpen(true)}
                title={t('auth.changePassword')}
                aria-label={t('auth.changePassword')}
                className="flex-1 flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-[#EAE4DA] bg-white hover:bg-[#FFF4ED] hover:border-[#F7945E] text-xs font-medium text-[#6E6A63] hover:text-[#1E1D1B] transition-colors cursor-pointer"
              >
                <Lock className="w-3.5 h-3.5 shrink-0" />
                <span className="truncate">{t('auth.changePassword')}</span>
              </button>
              <button
                type="button"
                onClick={handleSignOut}
                title={t('nav.signOut')}
                aria-label={t('nav.signOut')}
                className="p-1.5 px-2.5 rounded-xl border border-[#EAE4DA] bg-white hover:bg-[#FFF4ED] hover:border-[#F7945E] text-xs font-medium text-[#6E6A63] hover:text-[#E57A42] transition-colors shrink-0 cursor-pointer"
              >
                <LogOut className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </aside>
      )}

      {/* Desktop Collapsed Slim Icon Rail (never overlaps page content) */}
      {!desktopNavOpen && (
        <aside className="hidden md:flex w-12 shrink-0 border-r border-[#EAE4DA] bg-[#F2EFE8] flex-col items-center py-4 gap-2">
          <button
            type="button"
            onClick={() => toggleDesktopNav(true)}
            title={t('nav.showSidebar')}
            aria-label={t('nav.showSidebar')}
            className="w-9 h-9 rounded-2xl border border-[#EAE4DA] bg-white hover:bg-[#FFF4ED] hover:border-[#F7945E] text-[#6E6A63] hover:text-[#E57A42] shadow-card flex items-center justify-center transition-colors mb-2"
          >
            <PanelLeftOpen className="w-4 h-4" />
          </button>

          <nav className="flex-1 flex flex-col items-center gap-1.5">
            {NAV.map(({ to, labelKey, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                title={t(labelKey)}
                aria-label={t(labelKey)}
                className={({ isActive }) =>
                  `w-9 h-9 rounded-2xl flex items-center justify-center transition-all ${
                    isActive
                      ? 'bg-[#F7945E] text-[#1E1D1B] shadow-card'
                      : 'text-[#6E6A63] hover:text-[#1E1D1B] hover:bg-white/80'
                  }`
                }
              >
                <Icon className="w-4 h-4 shrink-0" />
              </NavLink>
            ))}
          </nav>
          {canInstall && (
            <button
              type="button"
              onClick={install}
              title={t('nav.installApp')}
              aria-label={t('nav.installApp')}
              className="w-9 h-9 rounded-2xl bg-[#21201E] hover:bg-[#32302D] text-[#F7945E] flex items-center justify-center shadow-card transition-colors cursor-pointer"
            >
              <Download className="w-4 h-4" />
            </button>
          )}
          <button
            type="button"
            onClick={() => setPwdModalOpen(true)}
            title={t('auth.changePassword')}
            aria-label={t('auth.changePassword')}
            className="w-9 h-9 rounded-2xl border border-[#EAE4DA] bg-white hover:bg-[#FFF4ED] hover:border-[#F7945E] text-[#6E6A63] hover:text-[#E57A42] flex items-center justify-center transition-colors mt-2 cursor-pointer"
          >
            <Lock className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={handleSignOut}
            title={t('nav.signOut')}
            aria-label={t('nav.signOut')}
            className="w-9 h-9 rounded-2xl border border-[#EAE4DA] bg-white hover:bg-[#FFF4ED] hover:border-[#F7945E] text-[#6E6A63] hover:text-[#E57A42] flex items-center justify-center transition-colors cursor-pointer"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </aside>
      )}

      {/* Mobile Standard Top Bar (non-chat routes) */}
      {!isMobileImmersiveChat && (
        <header className="md:hidden shrink-0 h-13 px-3.5 py-2.5 bg-[#F7F5F0] border-b border-[#EAE4DA] flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <img
              src="/icon.svg?v=2"
              alt="OpenPipe"
              className="w-8 h-8 rounded-xl shadow-sm shrink-0"
            />
            <span className="text-sm font-bold tracking-tight text-[#1E1D1B] truncate">OpenPipe</span>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {canInstall && (
              <button
                type="button"
                onClick={install}
                title={t('nav.installApp')}
                aria-label={t('nav.installApp')}
                className="w-8 h-8 rounded-xl bg-[#21201E] hover:bg-[#32302D] text-[#F7945E] flex items-center justify-center shadow-card transition-colors shrink-0"
              >
                <Download className="w-3.5 h-3.5" />
              </button>
            )}
            <LanguageSwitcher compact />
            <code className="text-[11px] text-[#E57A42] bg-white border border-[#EAE4DA] px-2 py-1 rounded-full font-semibold shadow-card">
              /v1
            </code>
            <button
              type="button"
              onClick={() => setPwdModalOpen(true)}
              title={t('auth.changePassword')}
              aria-label={t('auth.changePassword')}
              className="w-8 h-8 rounded-xl border border-[#EAE4DA] bg-white text-[#6E6A63] hover:text-[#E57A42] flex items-center justify-center shadow-card shrink-0"
            >
              <Lock className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={handleSignOut}
              title={t('nav.signOut')}
              aria-label={t('nav.signOut')}
              className="w-8 h-8 rounded-xl border border-[#EAE4DA] bg-white text-[#6E6A63] hover:text-[#E57A42] flex items-center justify-center shadow-card shrink-0"
            >
              <LogOut className="w-3.5 h-3.5" />
            </button>
          </div>
        </header>
      )}

      {/* Mobile Immersive Chat: Subtle Top Edge Pull Handle (swipe down or tap) */}
      {isMobileImmersiveChat && !mobileTopOpen && (
        <button
          type="button"
          onClick={() => setMobileTopOpen(true)}
          aria-label="Show top menu"
          title="Swipe down from top edge to show menu"
          className="md:hidden fixed top-0 left-1/2 -translate-x-1/2 z-30 px-6 pt-1 pb-2 flex items-center justify-center"
        >
          <span className="w-10 h-1 rounded-full bg-[#CFC8BC]/85" />
        </button>
      )}

      {/* Mobile Immersive Chat: Backdrop to dismiss revealed top/bottom bars */}
      {isMobileImmersiveChat && (mobileTopOpen || mobileBottomOpen) && (
        <div
          className="md:hidden fixed inset-0 z-30 bg-[#1E1D1B]/25 backdrop-blur-[1px]"
          onClick={() => {
            setMobileTopOpen(false);
            setMobileBottomOpen(false);
          }}
        />
      )}

      {/* Mobile Immersive Chat: Slide-Down Top Header Overlay */}
      {isMobileImmersiveChat && mobileTopOpen && (
        <header className="md:hidden fixed inset-x-0 top-0 z-40 px-4 py-2.5 bg-[#F7F5F0]/98 backdrop-blur-md border-b border-[#EAE4DA] shadow-soft flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <img
              src="/icon.svg?v=2"
              alt="OpenPipe"
              className="w-8 h-8 rounded-xl shadow-sm shrink-0"
            />
            <span className="text-sm font-bold tracking-tight text-[#1E1D1B]">OpenPipe</span>
          </div>
          <div className="flex items-center gap-2">
            <code className="text-[11px] text-[#E57A42] bg-white border border-[#EAE4DA] px-2.5 py-1 rounded-full font-semibold shadow-card">
              /v1
            </code>
            <button
              type="button"
              onClick={() => setMobileTopOpen(false)}
              aria-label="Hide top menu"
              className="p-1.5 rounded-full border border-[#EAE4DA] bg-white text-[#6E6A63] hover:text-[#1E1D1B]"
            >
              <ChevronUp className="w-4 h-4" />
            </button>
          </div>
        </header>
      )}

      {/* Main Content */}
      <main className="flex-1 min-h-0 overflow-auto">
        <Outlet />
      </main>

      {/* Mobile Immersive Chat: Visible Bottom Dock Pull Tab (swipe up or tap) */}
      {isMobileImmersiveChat && !mobileBottomOpen && (
        <div className="md:hidden shrink-0 h-[21px] bg-[#F7F5F0] flex items-end justify-center">
          <button
            type="button"
            onClick={() => setMobileBottomOpen(true)}
            aria-label="Show bottom navigation"
            title="Swipe up or tap to show navigation"
            className="h-[21px] px-8 rounded-t-2xl bg-[#21201E] hover:bg-[#33312E] text-[#F7945E] flex items-center justify-center shadow-[0_-2px_10px_rgba(30,29,27,0.18)] transition-colors"
          >
            <svg
              viewBox="0 0 28 8"
              fill="none"
              className="w-7 h-2.5"
              aria-hidden="true"
            >
              <path
                d="M2 6.5L14 1.5L26 6.5"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        </div>
      )}

      {/* Mobile Obsidian Charcoal Bottom Dock (Always shown on non-chat routes; swipe-up overlay on chat) */}
      {(!isMobileImmersiveChat || mobileBottomOpen) && (
        <nav
          className={`md:hidden shrink-0 bg-[#21201E] text-white rounded-t-[24px] px-2 pt-2 pb-1.5 safe-pb shadow-[0_-8px_24px_-8px_rgba(30,29,27,0.3)] ${
            isMobileImmersiveChat ? 'fixed inset-x-0 bottom-0 z-40' : ''
          }`}
        >
          {isMobileImmersiveChat && (
            <button
              type="button"
              onClick={() => setMobileBottomOpen(false)}
              aria-label="Hide bottom navigation"
              className="w-full flex items-center justify-center pb-1.5 text-[#8E8980] hover:text-white"
            >
              <ChevronDown className="w-4 h-4" />
            </button>
          )}
          <div className="grid grid-cols-6 items-center">
            {NAV.map(({ to, shortLabelKey, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                onClick={() => {
                  setMobileBottomOpen(false);
                  setMobileTopOpen(false);
                }}
                className="flex flex-col items-center justify-center py-1 gap-0.5 text-[10px] font-medium transition-all"
              >
                {({ isActive }) => (
                  <>
                    <span
                      className={`w-10 h-9 rounded-2xl flex items-center justify-center transition-all ${
                        isActive
                          ? 'bg-[#F7945E] text-[#1E1D1B] shadow-md scale-105'
                          : 'text-[#A39E95] active:text-white'
                      }`}
                    >
                      <Icon className="w-4 h-4 shrink-0" />
                    </span>
                    <span className={`truncate max-w-full ${isActive ? 'text-[#F7945E] font-semibold' : 'text-[#8E8980]'}`}>
                      {t(shortLabelKey)}
                    </span>
                  </>
                )}
              </NavLink>
            ))}
          </div>
        </nav>
      )}

      <ChangePasswordModal open={pwdModalOpen} onClose={() => setPwdModalOpen(false)} />
    </div>
  );
};
