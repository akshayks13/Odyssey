// Mirrors the Pydantic schemas in backend/models/schemas.py (subset used by the UI).

export interface Coordinates {
  lat: number;
  lng: number;
}

export interface Destination {
  name: string;
  region: string;
  coordinates: Coordinates;
  preference_score: number;
  description: string;
  tags: string[];
  weather_summary?: string | null;
  weather_risk: boolean;
  source?: string;
}

export interface RouteLeg {
  origin: string;
  destination: string;
  mode: "road" | "rail" | "air";
  distance_km: number;
  duration_hours: number;
  cost_inr: number;
  available: boolean;
  summary?: string | null;
  airline?: string | null;
  vehicle?: string | null;
  source?: string | null;
  reason?: string | null;
  date?: string | null;
  origin_coordinates?: Coordinates | null;
  destination_coordinates?: Coordinates | null;
}

export interface Route {
  ordered_destinations: string[];
  legs: RouteLeg[];
  total_distance_km: number;
  total_duration_hours: number;
  total_cost_inr: number;
  search_algorithm: string;
  nodes_expanded: number;
  return_leg?: RouteLeg | null;
}

export interface Hotel {
  name: string;
  destination: string;
  price_per_night_inr: number;
  rating: number;
  source: string;
}

export interface BudgetLineItem {
  category: string;
  amount_inr: number;
  notes: string;
}

export interface BudgetBreakdown {
  hotels_inr: number;
  food_inr: number;
  activities_inr: number;
  transport_inr: number;
  misc_inr: number;
  total_inr: number;
  ceiling_inr: number;
  over_budget_by_inr: number;
  selected_hotels: Hotel[];
  line_items: BudgetLineItem[];
  tradeoff_suggestions: string[];
  unpriced_items?: string[];
}

export interface ScheduledItem {
  activity_id: string;
  activity_name: string;
  destination: string;
  start_hour: number;
  end_hour: number;
  category: string;
  kind?: "activity" | "meal";
  cost_inr?: number;
  cost_known?: boolean;
  opening_hours_known?: boolean;
  source?: string;
  coordinates?: Coordinates | null;
  matches_interests?: string[];
  travel_minutes?: number | null;
}

export interface AlternativeActivity {
  id: string;
  name: string;
  destination: string;
  category: string;
  cost_inr: number;
  cost_known: boolean;
}

export interface StopEdit {
  day: number;
  activity_id: string;
  replace_id?: string;
  unpin?: boolean;
}

export interface ManualEdit {
  action: "add" | "move" | "earlier" | "later" | "remove" | "free";
  day: number;
  activity_id?: string;
  target_day?: number;
  name?: string;
  duration_minutes?: number;
}

export type TransferTarget = { day: number; side: "arrival" | "departure" };
export type TransportEdit = TransferTarget & { action: "transport"; mode: RouteLeg["mode"] };

export interface TransportTools {
  path: string;
  revision: number;
  target?: TransferTarget | null;
  plan: AgentStepEvent;
  preview?: AgentStepEvent | null;
  failure: string;
  busy: boolean;
  previewMode: (edit: TransportEdit) => Promise<boolean>;
  finish: (apply: boolean) => Promise<void>;
}

export interface DayWeather {
  summary: string;
  condition: string;
  tmin?: number | null;
  tmax?: number | null;
  rain_mm: number;
  rain_chance?: number | null;
  rainy: boolean;
  source: string;
}

export interface ItineraryDay {
  day_number: number;
  destination: string;
  date?: string | null;
  kind?: "sightseeing" | "travel" | "leisure";
  note?: string | null;
  weather?: DayWeather | null;
  items: ScheduledItem[];
  travel_leg?: RouteLeg | null;
  departure_leg?: RouteLeg | null;
  overnight_hotel?: Hotel | null;
}

export interface Itinerary {
  days: ItineraryDay[];
  total_cost_inr: number;
  optimization_score: number;
  score_breakdown: Record<string, number>;
}

export interface ValidationIssue {
  type: string;
  day?: number | null;
  severity: "low" | "medium" | "high";
  message: string;
  target_agent?: string | null;
  avoid?: string[];
}

export type AgentStatus = "pending" | "running" | "done" | "error" | "kept";

export interface TripInfo {
  duration_days: number;
  start_date?: string | null;
  travellers: number;
}


/** How an agent reached its answer: shown in the timeline as evidence of tool calling. */
export interface AgentMeta {
  tools?: string[];
  engine?: string | null;
  algorithms?: string[];
  note?: string;
}

export interface AgentStepEvent {
  type: "init" | "step_start" | "step_complete" | "tool_result" | "message" | "custom" | "done" | "error";
  thread_id?: string;
  editable?: boolean;
  agent?: string;
  tool?: string;
  message?: string;
  meta?: AgentMeta;
  data?: unknown;
  itinerary?: Itinerary | null;
  budget?: BudgetBreakdown | null;
  route?: Route | null;
  valid?: boolean | null;
  issues?: ValidationIssue[];
  score?: number | null;
  iteration_count?: number;
  selected_destinations?: Destination[];
  accommodation_options?: Hotel[];
  alternative_activities?: AlternativeActivity[];
  pinned_activities?: Record<string, number>;
  unscheduled_interests?: string[];
  changes?: { added: string[]; removed: string[]; rescheduled: string[]; budget_delta_inr: number | null };
  trip?: TripInfo | null;
  assumptions?: string[];
  reply?: string | null;
  summary?: string | null;
  reran_from?: string | null;
}

export const EDIT_AGENT = "edit_router";

export const AGENT_ORDER = [
  "trip_analyst",
  "destination_agent",
  "mobility_agent",
  "budget_agent",
  "itinerary_architect",
  "critic_replanner",
] as const;

export const STEP_LABELS: Record<string, string> = {
  edit_router: "Your change",
  trip_analyst: "Your request",
  destination_agent: "Destinations",
  mobility_agent: "Routes",
  budget_agent: "Budget",
  itinerary_architect: "Schedule",
  critic_replanner: "Review",
};
