import {
  AlertTriangle, ArrowRight, Bell, Blocks, BookOpen, Brain, GitBranch, Camera, MessageSquare, Check, Paperclip,
  Coffee, Cpu, Database, FileDiff, MoreHorizontal, ChevronDown, Download, Eye, File, Folder, Github, Globe, Hammer,
  HelpCircle, History, Key, Layers, ChevronLeft, Lock, Mail, Monitor, Moon, Palette, Pause, PenLine, Pin, Plug, Plus,
  GitPullRequest, RefreshCw, ChevronRight, ScanLine, Search, Send, Settings, Shield, Sparkles, Square, CircleStop,
  ListChecks, SquareTerminal, Type, CaseSensitive, ChevronUp, ArrowUpRight, User, Volume2, VolumeX, Workflow, Wrench, X, Zap, Webcam, AppWindow,
  Mic, MicOff, AudioLines,
  Move, Minus, Box, Play, Trash2, Image as ImageIcon, FileText, ExternalLink, Maximize2, Minimize2, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen,
  type LucideIcon,
} from "lucide-react";

// The icon names the approved boards use (gen_screens.py's P dict), mapped to lucide.
export const ICONS = {
  alert: AlertTriangle, arrow: ArrowRight, bell: Bell, blocks: Blocks, book: BookOpen, brain: Brain, branch: GitBranch,
  camera: Camera, chat: MessageSquare, check: Check, clip: Paperclip, coffee: Coffee, cpu: Cpu, db: Database, diff: FileDiff,
  dots: MoreHorizontal, down: ChevronDown, download: Download, eye: Eye, file: File, folder: Folder, github: Github,
  globe: Globe, hammer: Hammer, help: HelpCircle, history: History, key: Key, layers: Layers, left: ChevronLeft, lock: Lock,
  mail: Mail, monitor: Monitor, moon: Moon, palette: Palette, pause: Pause, pen: PenLine, pin: Pin, plug: Plug, plus: Plus,
  pr: GitPullRequest, refresh: RefreshCw, right: ChevronRight, scan: ScanLine, search: Search, send: Send, settings: Settings,
  shield: Shield, sparkles: Sparkles, square: Square, stop: CircleStop, tasks: ListChecks, terminal: SquareTerminal,
  type: Type, type2: CaseSensitive, up: ChevronUp, upright: ArrowUpRight, user: User, volume: Volume2, workflow: Workflow,
  wrench: Wrench, x: X, zap: Zap, webcam: Webcam, window: AppWindow,
  box: Box, play: Play, trash: Trash2, image: ImageIcon, doc: FileText, external: ExternalLink,
  mic: Mic, micOff: MicOff, wave: AudioLines, mute: VolumeX,
  move: Move, minus: Minus, maximize: Maximize2, restore: Minimize2,
  panelLeftClose: PanelLeftClose, panelLeftOpen: PanelLeftOpen, panelRightClose: PanelRightClose, panelRightOpen: PanelRightOpen,
} satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof ICONS;

export function Icon({ name, size = 16, className, style }: { name: IconName; size?: number; className?: string; style?: React.CSSProperties }) {
  const C = ICONS[name];
  return <C className={className ? `i ${className}` : "i"} width={size} height={size} strokeWidth={2} aria-hidden style={style} />;
}
