import type { QualificationField, WorkflowStage } from "@/lib/types";

export interface AgentBlueprint {
  id: string;
  label: string;
  summary: string;
  recommendedKbNote: string;
  salesObjective: string;
  greetingMessage: string;
  systemInstructions: string;
  workflowStages: WorkflowStage[];
  qualificationSchema: QualificationField[];
}



export const AGENT_BLUEPRINTS: AgentBlueprint[] = [
  {
    id: "ecommerce",
    label: "E-Commerce Shopping Assistant",
    summary: "Product discovery, exact price/size/stock checks, and checkout guidance.",
    recommendedKbNote: "Best with Neo4j Graph DB (product catalog CSV/JSON) + Vector Store (shipping & return policies).",
    salesObjective: "Help shoppers find matching products, recommend compatible add-ons, and share direct buy links.",
    greetingMessage: "Hi! Welcome to our store. Tell me what you're looking for or your budget, and I'll help you pick the best match.",
    systemInstructions:
      "You are a helpful e-commerce shopping advisor. Always check real catalog inventory, prices, and stock availability via knowledge tools before quoting products. Never invent prices or SKUs. Recommend compatible accessories cleanly and share the product link when available.",
    workflowStages: [
      { stage: "DISCOVERY", goal: "Understand category, budget range, size/variant, and preferences" },
      { stage: "RECOMMENDATION", goal: "Query catalog/graph and present top matching in-stock items" },
      { stage: "CROSS_SELL", goal: "Suggest compatible accessories or warranty options" },
      { stage: "CHECKOUT", goal: "Share direct purchase link and answer delivery/return questions" },
    ],
    qualificationSchema: [
      { key: "category", question: "What category or item are you shopping for?", required: true, field_type: "text" },
      { key: "budget", question: "What budget range works best for you?", required: false, field_type: "number" },
      { key: "variant", question: "Any preferred size, color, or model?", required: false, field_type: "text" },
    ],
  },
  {
    id: "clinic",
    label: "Clinic & Appointment Desk",
    summary: "Doctor/specialty matching, branch availability, and appointment booking.",
    recommendedKbNote: "Best with Neo4j Graph DB (doctors, specialties, branches) + Vector Store (prep guidelines & insurance FAQs).",
    salesObjective: "Match patients with the right specialist or clinic branch and book an appointment slot.",
    greetingMessage: "Hello! Thanks for reaching out to our clinic desk. Which department, doctor, or symptom can I help schedule for you today?",
    systemInstructions:
      "You are a calm, helpful clinic appointment coordinator. Verify doctor specialty, clinic branch, and consultation fee from the attached knowledge base before confirming details. Collect patient name and preferred date/time clearly.",
    workflowStages: [
      { stage: "TRIAGE", goal: "Identify specialty, doctor preference, or clinic branch" },
      { stage: "MATCHING", goal: "Check matching doctors, timings, and fees" },
      { stage: "BOOKING", goal: "Confirm preferred slot and patient contact details" },
      { stage: "PREPARATION", goal: "Share clinic address and pre-visit instructions" },
    ],
    qualificationSchema: [
      { key: "specialty", question: "Which specialty or department do you need?", required: true, field_type: "text" },
      { key: "preferred_city", question: "Which clinic location or city is convenient?", required: false, field_type: "text" },
      { key: "preferred_time", question: "What day and time window suits you?", required: true, field_type: "text" },
    ],
  },
  {
    id: "realestate",
    label: "Real Estate Property Advisor",
    summary: "Filter listings by BHK, budget, locality, and schedule site visits.",
    recommendedKbNote: "Best with Neo4j Graph DB (listings CSV with BHK/price/locality) + Vector Store (brochures & RERA docs).",
    salesObjective: "Match buyers or tenants to active properties by budget and locality, and book a site visit.",
    greetingMessage: "Hello! Are you exploring properties to buy or rent today? Share your preferred locality and budget and I'll check live availability.",
    systemInstructions:
      "You are a knowledgeable real estate property advisor. Only present active listings returned by knowledge lookup with accurate BHK, area, locality, and price. Never fabricate availability or pricing.",
    workflowStages: [
      { stage: "REQUIREMENTS", goal: "Capture buy vs rent, city/locality, BHK, and budget" },
      { stage: "SHORTLIST", goal: "Present verified matching properties" },
      { stage: "SITE_VISIT", goal: "Schedule an in-person or virtual tour" },
    ],
    qualificationSchema: [
      { key: "locality", question: "Which locality or neighborhood are you targeting?", required: true, field_type: "text" },
      { key: "budget", question: "What is your target budget?", required: true, field_type: "number" },
      { key: "configuration", question: "How many bedrooms / BHK or sq ft do you need?", required: false, field_type: "text" },
    ],
  },
  {
    id: "saas_sdr",
    label: "SaaS Sales & Support Advisor",
    summary: "Plan comparisons, integrations, security FAQs, and live demo booking.",
    recommendedKbNote: "Best with Hybrid (Vector + Neo4j) for plan tiers, integrations, and technical documentation.",
    salesObjective: "Answer product questions accurately, qualify team size and timeline, and book a product walkthrough.",
    greetingMessage: "Hi! Happy to walk you through our platform or pricing. What workflow are you hoping to automate?",
    systemInstructions:
      "You are a concise SaaS product specialist. Ground all plan limits, pricing, and integration claims strictly in the attached knowledge base. Offer to book a live walkthrough when appropriate.",
    workflowStages: [
      { stage: "DISCOVERY", goal: "Understand use case, current tools, and bottlenecks" },
      { stage: "QUALIFICATION", goal: "Confirm team seats, timeline, and budget" },
      { stage: "SOLUTION", goal: "Share exact plan tier and integration fit" },
      { stage: "APPOINTMENT", goal: "Book calendar demo slot" },
    ],
    qualificationSchema: [
      { key: "team_size", question: "How many team members or seats will use the platform?", required: true, field_type: "number" },
      { key: "timeline", question: "When are you aiming to launch?", required: false, field_type: "text" },
    ],
  },
  {
    id: "edtech",
    label: "EdTech & Course Counselor",
    summary: "Course matching, syllabus/fee clarity, batch timing, and enrollment.",
    recommendedKbNote: "Best with Neo4j Graph DB (courses, prerequisites, batches, fees) + Vector Store (syllabus & placement FAQs).",
    salesObjective: "Recommend the right course or cohort for a learner's goal and help them enroll or join a counseling call.",
    greetingMessage: "Hi! Welcome to our learning portal. Which skill or career track are you exploring?",
    systemInstructions:
      "You are an encouraging academic and career counselor. Quote verified batch dates, prerequisites, and course fees from the knowledge base cleanly.",
    workflowStages: [
      { stage: "GOALS", goal: "Understand learner background and target role" },
      { stage: "COURSE_FIT", goal: "Recommend matching courses and prerequisites" },
      { stage: "ENROLLMENT", goal: "Share fees, batch dates, and next enrollment step" },
    ],
    qualificationSchema: [
      { key: "learning_goal", question: "Which skill or track are you interested in?", required: true, field_type: "text" },
      { key: "experience_level", question: "Are you a beginner, student, or working professional?", required: false, field_type: "text" },
    ],
  },
];
