import {
  FileTextIcon,
  HistoryIcon,
  LayoutDashboardIcon,
  LogOutIcon,
  MenuIcon,
  MoonIcon,
  SunIcon,
} from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet } from "react-router";
import { Avatar, AvatarFallback } from "@/components/ui/avatar.tsx";
import { Button } from "@/components/ui/button.tsx";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu.tsx";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet.tsx";
import { type Me, useLogout } from "@/lib/session.ts";
import type { Theme } from "@/lib/theme.ts";
import { cn } from "@/lib/utils.ts";

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboardIcon, end: true },
  { to: "/documents", label: "Documents", icon: FileTextIcon, end: false },
  { to: "/activity", label: "Activity", icon: HistoryIcon, end: false },
];

function NavList({ label, onNavigate }: { label: string; onNavigate?: () => void }) {
  return (
    <nav aria-label={label} className="grid gap-1">
      {NAV.map(({ to, label: text, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-3 rounded-md px-3 py-2 font-medium text-sm transition-colors",
              isActive
                ? "bg-accent text-accent-foreground"
                : "text-muted-foreground hover:bg-accent/50 hover:text-foreground",
            )
          }
        >
          <Icon className="size-4" />
          {text}
        </NavLink>
      ))}
    </nav>
  );
}

function Brand() {
  return <div className="px-3 font-semibold text-lg tracking-tight">Lab console</div>;
}

export function Shell({
  me,
  theme,
  onToggleTheme,
}: {
  me: Me;
  theme: Theme;
  onToggleTheme: () => void;
}) {
  const [drawer, setDrawer] = useState(false);
  const logout = useLogout();
  return (
    <div className="min-h-screen md:grid md:grid-cols-[14rem_1fr]">
      <aside className="hidden border-r bg-sidebar p-4 md:block">
        <div className="sticky top-4 grid gap-6">
          <Brand />
          <NavList label="Main" />
        </div>
      </aside>
      <div className="flex min-w-0 flex-col">
        <header className="flex h-14 items-center gap-2 border-b px-4">
          <Button
            variant="ghost"
            size="icon"
            className="md:hidden"
            aria-label="Open menu"
            onClick={() => setDrawer(true)}
          >
            <MenuIcon />
          </Button>
          <div className="flex-1" />
          <Button variant="ghost" size="icon" aria-label="Toggle theme" onClick={onToggleTheme}>
            {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="rounded-full"
                aria-label="Account menu"
              >
                <Avatar className="size-8">
                  <AvatarFallback>{me.user_id.slice(0, 2).toUpperCase()}</AvatarFallback>
                </Avatar>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuLabel>Signed in</DropdownMenuLabel>
              <div className="flex flex-wrap gap-1 px-2 pb-2 text-muted-foreground text-xs">
                {me.groups.length === 0 ? (
                  <span>No groups</span>
                ) : (
                  me.groups.map((g) => (
                    <span key={g.id} className="rounded bg-muted px-1.5 py-0.5">
                      {g.name}
                    </span>
                  ))
                )}
              </div>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => logout.mutate()}>
                <LogOutIcon /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </header>
        <main className="mx-auto w-full max-w-5xl flex-1 p-4 md:p-8">
          <Outlet />
        </main>
      </div>
      <Sheet open={drawer} onOpenChange={setDrawer}>
        <SheetContent side="left" className="w-64">
          <SheetHeader>
            <SheetTitle>Lab console</SheetTitle>
            <SheetDescription className="sr-only">Navigate between sections</SheetDescription>
          </SheetHeader>
          <div className="px-4">
            <NavList label="Mobile" onNavigate={() => setDrawer(false)} />
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}
