# ---- build stage: compile the Vite app ----
FROM node:20-alpine AS build
WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .

# Vite inlines env at BUILD time. Override per environment via --build-arg.
ARG VITE_TOKEN_ENDPOINT=http://localhost:8000/token
ENV VITE_TOKEN_ENDPOINT=$VITE_TOKEN_ENDPOINT
RUN npm run build

# ---- serve stage: static files via nginx ----
FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
