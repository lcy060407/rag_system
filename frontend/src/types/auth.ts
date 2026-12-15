export type AuthUser = {
  id: string;
  username: string;
  display_name: string;
  role: string;
};

export type AuthResponse = {
  token: string;
  token_type: "bearer";
  expires_at: string;
  user: AuthUser;
};

export type LoginPayload = {
  username: string;
  password: string;
};

export type RegisterPayload = LoginPayload & {
  display_name: string;
  invite_code: string;
};
