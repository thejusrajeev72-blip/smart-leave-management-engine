window.LEAVE_PORTAL_CONFIG = {
  // Replace these with outputs from `sam deploy` when hosting on S3
  API_BASE_URL: "[https://gjn3kugxsi.execute-api.ap-south-1.amazonaws.com](https://gjn3kugxsi.execute-api.ap-south-1.amazonaws.com)",
  COGNITO_DOMAIN: "",
  COGNITO_CLIENT_ID: "",
  REDIRECT_URI: window.location.origin + window.location.pathname,
  DEMO_MODE: true
};
