export interface CustomerProfileInput {
  name: string;
  segment?: string | null;
  contact?: string | null;
  pain_points: string[];
  symptoms: string[];
  root_cause?: string | null;
  notes?: string | null;
}

export interface CustomerProfile extends CustomerProfileInput {
  id: string;
  user_id: string;
  created_at: string;
  updated_at: string;
}
